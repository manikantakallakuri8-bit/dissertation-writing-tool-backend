from typing import List, Optional
from pydantic import BaseModel,validator



class Author(BaseModel):
    name: str
    link: Optional[str] = None

class Paper(BaseModel):
    title: str
    abstract: str
    authors: List[Author]
    link: str
    journal: Optional[str] = None
    publication_year: Optional[int] = None
    volume: Optional[str] = None
    issue: Optional[str] = None
    pages: Optional[str] = None

    @validator('title', 'abstract', 'link')
    def validate_non_empty(cls, v):
        if not v:
            raise ValueError('Field cannot be empty')
        return v

class SearchResults(BaseModel):
    total_results: int
    start: int
    num: int
    results: List[Paper]

    
# User Model
class User(BaseModel):
    uid: str

# Template Model
class Template(BaseModel):
    id: Optional[str]
    title: str
    content: str

