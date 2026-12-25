# models/lala_store_blog.py
from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime

class BlogPost(BaseModel):
    id: Optional[str] = None
    title: str
    body: Optional[str] = ""
    image: Optional[str] = ""
    createdAt: Optional[datetime] = Field(default_factory=datetime.utcnow)

class BlogCreate(BaseModel):
    sellerId: str
    title: str
    body: Optional[str] = ""
    image: Optional[str] = ""

class BlogUpdate(BaseModel):
    title: Optional[str] = None
    body: Optional[str] = None
    image: Optional[str] = None