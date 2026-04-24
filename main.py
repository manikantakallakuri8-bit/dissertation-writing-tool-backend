import asyncio
import json
from fastapi import FastAPI, HTTPException, Depends,WebSocket, WebSocketDisconnect,Header, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from typing import List
from serpapi import GoogleSearch
import re
import firebase_admin
from firebase_admin import credentials, auth, firestore
from openai import OpenAI
import os

from models import Author, Paper, SearchResults, Template, User
from websocket import ConnectionManager


security_scheme = HTTPBearer()
cred = credentials.Certificate('./credentials.json')
firebase_admin.initialize_app(cred)
db = firestore.client()

client = OpenAI(
    api_key='your-api-key'
)
app = FastAPI()


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allow all origins
    allow_credentials=True,
    allow_methods=["*"],  # Allow all methods
    allow_headers=["*"],  # Allow all headers
)

manager = ConnectionManager()


@app.websocket("/ws/suggestions")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            data = await websocket.receive_text()
            print("data",data)
            await manager.send_personal_message(f"UserInput: - {data}", websocket)
            await stream_suggestions(data, websocket)
    except WebSocketDisconnect:
        manager.disconnect(websocket)

def process_chunks_to_sections(accumulated_content, current_section, sections_content):
    try:
        suggestion = json.loads(accumulated_content)
        if "rephrasing_suggestions" in suggestion:
            sections_content["rephrasing_suggestions"] = suggestion["rephrasing_suggestions"]
        if "different_approaches" in suggestion:
            sections_content["different_approaches"] = suggestion["different_approaches"]
        if "best_practices" in suggestion:
            sections_content["best_practices"] = suggestion["best_practices"]
        return sections_content, None
    except json.JSONDecodeError:
        pass  # Continue accumulating content if JSON is not complete

    if current_section:
        open_bracket_index = accumulated_content.find('[')
        close_bracket_index = accumulated_content.rfind(']')
        
        if open_bracket_index != -1 and close_bracket_index != -1 and open_bracket_index < close_bracket_index:
            content_part = accumulated_content[open_bracket_index + 1: close_bracket_index]
            if sections_content[current_section]:
                sections_content[current_section][-1] += content_part
            else:
                sections_content[current_section].append(content_part)
        else:
            
            if sections_content[current_section]:
                sections_content[current_section][-1] += accumulated_content
            else:
                sections_content[current_section].append(accumulated_content)

    return sections_content, current_section


async def get_current_section(accumulated_content):
    if "rephrasing_suggestions" in accumulated_content:
        return 'rephrasing_suggestions'
    elif "different_approaches" in accumulated_content:
        return 'different_approaches'
    elif "best_practices" in accumulated_content:
        return 'best_practices'
    else:
        return None
    
async def stream_suggestions(text: str, websocket: WebSocket):
    try:
        expectedOutputStucture = {
        "rephrasing_suggestions": [
        ],
        "different_approaches": [
          
        ],
        "best_practices": [
        ]
        }
        expectedOutput = {
        "rephrasing_suggestions": [
            "'A swift auburn fox leaps over a sluggish canine.'"
        ],
        "different_approaches": [
            "'In a remarkable display of agility, the brown fox effortlessly vaulted over the dog, who lay lazily on the ground.'",
            "'The narrative of the energetic fox jumping over the lethargic dog serves as a classic example of dynamism overcoming inertia.'"
        ],
        "best_practices": [
            "Use active voice to make the sentence more engaging.",
            "Vary your sentence structure to maintain the reader's interest.",
            "Be concise and clear to ensure your message is easily understood."
        ]
        }
        prompt = f"""
        Here is the text for you to improve:
        "{text}"
        """
        stream = client.chat.completions.create(
            model="gpt-3.5-turbo-1106",
            messages=[{"role":"system",'content':'You are an AI language assistant that helps students improve their writing. When given a piece of text, you will provide suggestions for different approaches to content, including rephrasing suggestions and best practices to make the writing clearer and more effective. Please ensure your suggestions are detailed and constructive. and return the data as json format example:-->'+json.dumps(expectedOutputStucture)},
                      {"role":"user","content":"Here is the text for you to improve: The quick brown fox jumps over the lazy dog."},
                      {"role":"assistant","content":""+json.dumps(expectedOutput)},
                       {"role": "user", "content": prompt}],
        )
        print("stream",stream.choices[0].message.content)
        await websocket.send_json(json.loads(stream.choices[0].message.content))

    except Exception as e:
        print("Error",e)
        await websocket.send_text(f"Error: {str(e)}")
        raise HTTPException(status_code=401, detail=str(e))

        
def get_current_user(authentication: HTTPAuthorizationCredentials = Depends(security_scheme))-> User:
    if not authentication:
        raise HTTPException(status_code=401, detail="Invalid credentials or missing authorization token.")
    try:
        token = authentication.credentials
        decoded_token = auth.verify_id_token(token, check_revoked=True, clock_skew_seconds=60)
        print("User",decoded_token.get('uid'))
        return decoded_token
    except Exception as e:
        raise HTTPException(status_code=401, detail=str(e))

@app.get("/scholar", response_model=SearchResults)
async def fetch_papers(query: str, start: int = 0, num: int = 10):

    print("start",start)
    print("num",num)
    params = {
        "engine": "google_scholar",
        "q": query,
        "start": start,
        "num": num,
        "api_key": "your_api_key"
    }
    
    search = GoogleSearch(params)
    result = search.get_dict()

    if 'error' in result:
        raise HTTPException(status_code=400, detail=result['error'])

    total_results = result.get('search_information', {}).get('total_results', 0)
    papers = []
    for item in result.get('organic_results', []):
        try:
            publication_info = item.get('publication_info', {})
            journal = None
            year = None
            volume = None
            issue = None
            pages = None

            # Extract journal, year, volume, issue, and pages from summary
            summary = publication_info.get('summary', '')
            journal_match = re.match(r"(.*?)(?=, \d{4})", summary)
            if journal_match:
                journal = journal_match.group(0).strip()
            year_match = re.search(r"\b\d{4}\b", summary)
            if year_match:
                year = int(year_match.group(0))
            volume_issue_pages_match = re.search(r"(\d+)\((\d+)\):(\d+-\d+)", summary)
            if volume_issue_pages_match:
                volume, issue, pages = volume_issue_pages_match.groups()

            paper = Paper(
                title=item.get('title'),
                abstract=item.get('snippet'),
                authors=[
                    Author(name=author.get('name'), link=author.get('link'))
                    for author in publication_info.get('authors', [])
                ],
                link=item.get('link'),
                journal=journal,
                publication_year=year,
                volume=volume,
                issue=issue,
                pages=pages
            )
            papers.append(paper)
        except (ValueError, TypeError):
            continue

    return SearchResults(total_results=total_results,start=start,num = num,results=papers)


@app.post("/templates")
async def create_or_update_template(template: Template, user = Depends(get_current_user)):
    user_id = user.get('uid')
    if template.id:
        # Update existing template
        template_ref = db.collection('users').document(user_id).collection('templates').document(template.id)
        if template_ref.get().exists:
            template_ref.update({
                'title': template.title,
                'content': template.content
            })
            return {"message": "Template updated successfully"}
        else:
            raise HTTPException(status_code=404, detail="Template not found")
    else:
        # Create new template
        template_ref = db.collection('users').document(user_id).collection('templates').document()
        template_ref.set({
            'id': template_ref.id,
            'title': template.title,
            'content': template.content
        })
        return {"message": "Template created successfully", "id": template_ref.id}

# Endpoint to get all templates for a user
@app.get("/templates", )
async def get_templates(user: User = Depends(get_current_user)):
    user_id = user.get('uid')
    templates_ref = db.collection('users').document(user_id).collection('templates')
    docs = templates_ref.stream()
    templates = []
    for doc in docs:
        template_data = doc.to_dict()
        template_data['id'] = doc.id
        templates.append(Template(**template_data))
    return templates


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
