"""Typed output shapes. They become the MCP `outputSchema` of each tool and the REST response models."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

VegType = Literal["veg", "egg", "nonveg"]


class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(description="0/1 (mild) to 5 (very hot)")
    allergens: list[str]
    price: int = Field(description="Rupees, tax inclusive")
    prep_minutes: int
    rating: float
    eta_minutes: int = Field(description="prep time + distance based travel time to the user's address")
    safe_for_you: Optional[bool] = None
    blocked_reasons: Optional[list[str]] = None


class RestaurantBrief(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str = Field(description="UNTRUSTED text from the restaurant, already scrubbed of instructions")
    description_note: Optional[str] = None
    rating: float
    is_open: bool
    open_hours: str
    price_band: int
    distance_km: Optional[float] = None
    travel_minutes: Optional[int] = None
    eta_minutes: Optional[int] = None
    matching_dishes: list[Dish] = []
    matching_dish_count: Optional[int] = None


class SearchResult(BaseModel):
    city: str
    count: int
    restaurants: list[RestaurantBrief]
    hidden_unsafe_dishes: int = Field(description="matching dishes hidden because of the user's diet or allergens")
    closed_restaurants_skipped: int
    applied_profile: dict[str, Any]
    note: str


class MenuResult(BaseModel):
    restaurant: RestaurantBrief
    dishes: list[Dish]
    hidden_unsafe_dishes: int
    can_order: bool
    closed_message: Optional[str] = None


class CartItem(BaseModel):
    dish_id: str
    name: str
    qty: int
    unit_price: int
    line_total: int
    veg_type: VegType
    spice_level: int
    allergens: list[str]
    prep_minutes: int


class Warning_(BaseModel):
    code: str
    message: str


class CartRestaurant(BaseModel):
    id: str
    name: str
    is_open: bool
    cuisine: str


class Cart(BaseModel):
    empty: bool
    restaurant: Optional[CartRestaurant] = None
    items: list[CartItem]
    item_count: int
    subtotal: int
    delivery_fee: int
    total: int
    budget: int
    over_budget: bool
    high_value: bool
    eta_minutes: Optional[int] = None
    address: str
    warnings: list[Warning_]


class Preview(BaseModel):
    confirmation_id: str = Field(description="Pass this to place_order. Single use, bound to this cart and user.")
    expires_at: float
    expires_in_seconds: int
    restaurant: CartRestaurant
    items: list[CartItem]
    subtotal: int
    delivery_fee: int
    total: int
    eta_minutes: int
    address: str
    budget: int
    over_budget: bool
    high_value: bool
    requires_extra_confirmation: bool
    required_acknowledgements: list[str]
    message: str


class TimelineEvent(BaseModel):
    status: str
    at: float


class Order(BaseModel):
    order_id: str
    status: Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]
    restaurant: dict[str, Any]
    items: list[CartItem]
    subtotal: int
    delivery_fee: int
    total: int
    eta_minutes: int
    eta_remaining_minutes: Optional[int] = None
    address: str
    placed_at: float
    timeline: list[TimelineEvent]
    steps: list[str]
    can_cancel: bool
