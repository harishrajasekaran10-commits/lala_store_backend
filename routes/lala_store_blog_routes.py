# routes/lala_store_blog_routes.py
from fastapi import APIRouter, HTTPException, status
from typing import List
from bson import ObjectId
from datetime import datetime
from fastapi.responses import JSONResponse

# CORRECTED IMPORT: Using your project's mongo connection
from utils.database import mongo

# Import models
from models.lala_store_blog import BlogCreate, BlogUpdate, BlogPost

# ✅ ONE single router definition
router = APIRouter(
    prefix="/api/lalastore-blog",
    tags=["Blogs"]
)

def get_blog_limit(plan: str) -> int:
    """Helper to determine max blogs based on plan"""
    plan = (plan or "starter").lower()
    if plan == "pro":
        return 999999  # Unlimited
    if plan == "growth":
        return 25
    return 5  # Default Starter


@router.get("/single/{seller_id}/{blog_id}")
def get_single_blog(seller_id: str, blog_id: str):
    """Fetch a single blog post by its ID from the store content array"""
    try:
        # ✅ Correct collection name
        store_content = mongo.db.lala_store_storecontent.find_one({"sellerId": seller_id})
        if not store_content:
            raise HTTPException(status_code=404, detail="Store content not found")

        # Find the specific blog in the array by its custom 'id' field
        blogs = store_content.get("blogs", [])
        blog = next((b for b in blogs if b.get("id") == blog_id or str(b.get("_id")) == blog_id), None)

        if not blog:
            raise HTTPException(status_code=404, detail="Blog post not found")

        return {"success": True, "blog": blog}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{seller_id}")
def get_blogs(seller_id: str):
    """Fetch all blogs for a specific seller from the store content document"""
    try:
        # ✅ Correct collection name
        store_content = mongo.db.lala_store_storecontent.find_one({"sellerId": seller_id})
        
        if not store_content:
            return {"success": True, "blogs": []}

        blogs = store_content.get("blogs", [])
        
        return {"success": True, "blogs": blogs}
        
    except Exception as e:
        print(f"❌ BLOG FETCH ERROR: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))
    
@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_blog(blog: BlogCreate):
    """Create a new blog post, enforcing plan limits"""
    try:
        shop = await mongo.db.lala_store_shopnames.find_one({"_id": ObjectId(blog.sellerId)})
    except:
        raise HTTPException(status_code=400, detail="Invalid Seller ID format")
        
    if not shop:
        raise HTTPException(status_code=404, detail="Shop not found")
    
    plan = shop.get("subscriptionPlan", "Starter")
    limit = get_blog_limit(plan)
    
    current_count = await mongo.db.lala_store_blogs.count_documents({"sellerId": blog.sellerId})
    if current_count >= limit:
        raise HTTPException(
            status_code=403, 
            detail=f"Limit reached: Your {plan} plan allows a maximum of {limit} blog posts. Please upgrade."
        )

    new_blog = blog.dict()
    new_blog["createdAt"] = datetime.utcnow()
    
    result = await mongo.db.lala_store_blogs.insert_one(new_blog)
    
    return {
        "success": True, 
        "message": "Blog created successfully", 
        "id": str(result.inserted_id)
    }


@router.put("/{blog_id}")
async def update_blog(blog_id: str, blog: BlogUpdate):
    """Update an existing blog"""
    update_data = {k: v for k, v in blog.dict().items() if v is not None}
    if not update_data:
        raise HTTPException(status_code=400, detail="No fields to update")
        
    update_data["updatedAt"] = datetime.utcnow()
    
    try:
        result = await mongo.db.lala_store_blogs.update_one(
            {"_id": ObjectId(blog_id)},
            {"$set": update_data}
        )
    except:
        raise HTTPException(status_code=400, detail="Invalid Blog ID format")
    
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Blog not found or no changes made")
        
    return {"success": True, "message": "Blog updated"}


@router.delete("/{seller_id}/{blog_id}")
async def delete_blog(seller_id: str, blog_id: str):
    """Delete a blog post instantly by pulling it out of the store_content array."""
    try:
        # Use MongoDB's $pull operator to instantly remove the item from the array
        result = await mongo.db.lalastore_store_content.update_one(
            {"sellerId": seller_id},
            {"$pull": {"blogs": {"id": blog_id}}}
        )
        
        if result.modified_count == 0:
            return {"success": True, "message": "Blog removed (not found in DB)"}
            
        return {"success": True, "message": "Blog deleted from DB"}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))