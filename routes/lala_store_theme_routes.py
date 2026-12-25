# routes/lala_store_theme_routes.py
from fastapi import APIRouter
from typing import List

router = APIRouter(
    prefix="/api/lalastore-theme",
    tags=["Themes"]
)

# Define the limits here
THEME_TIERS = {
    "starter": ["classic", "grocery", "boutique", "electronics", "bakery", "wellness", "bookstore","perfume"],
    "growth": ["classic", "grocery", "boutique", "electronics", "bakery", "wellness", "bookstore", 
               "organic", "gift", "jewellery", "toystore", "atelier", "woods", "sweets", "footwear", "restaurant", "fashion", "cafe", "perfume"],
    "pro": ["classic", "grocery", "boutique", "electronics", "bakery", "wellness", "bookstore", 
            "organic", "gift", "jewellery", "toystore", "atelier", "woods", "sweets", "footwear", "restaurant", "fashion", "cafe" ,"perfume"]
}

@router.get("/allowed/{plan}")
async def get_allowed_themes(plan: str):
    """Returns the list of theme IDs the current plan can use"""
    # Clean the plan string (e.g. "Free Plan" -> "starter")
    p = plan.lower().replace(" ", "")
    if "pro" in p:
        tier = "pro"
    elif "growth" in p:
        tier = "growth"
    else:
        tier = "starter"
        
    return {"allowedThemes": THEME_TIERS[tier]}