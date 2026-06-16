"""
Data models for the Pizzeria AI system.

Pydantic models defining the core domain entities: zones, customers,
pizzas, orders, and delivery routes. These models enforce schema
validation and serve as the single source of truth for data structures
shared across the database, tools, and pipeline layers.

Migrated from LLM_writing/models.py — original business logic preserved.
"""

from datetime import datetime
from typing import List, Optional
from enum import Enum
from pydantic import BaseModel, Field


class ZoneType(str, Enum):
    INTERNE = "interne"
    LIMITROFE = "limitrofe"
    PERIFERICHE_CRITICHE = "periferiche_critiche"


class OrderStatus(str, Enum):
    PENDING = "pending"
    PROVISIONAL = "provisional"
    CONFIRMED = "confirmed"
    PREPARING = "preparing"
    BAKING = "baking"
    READY = "ready"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class RouteStatus(str, Enum):
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class SessionState(str, Enum):
    """States for an active phone call session."""
    GREETING = "greeting"
    COLLECTING_ORDER = "collecting_order"
    COLLECTING_ADDRESS = "collecting_address"
    COLLECTING_TIME = "collecting_time"
    CHECKING_AVAILABILITY = "checking_availability"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    TRANSFERRED_TO_HUMAN = "transferred_to_human"
    ENDED = "ended"


class Location(BaseModel):
    address: str = Field(..., description="Indirizzo completo (via, numero civico)")
    zone_name: str = Field(..., description="Nome della frazione o paese (es. Asparetto, Salizzole)")
    zone_type: ZoneType = Field(..., description="Tipo di zona logistica")
    lat: Optional[float] = None
    lng: Optional[float] = None


class Customer(BaseModel):
    phone_number: str = Field(..., description="Numero di telefono del cliente, usato come ID")
    name: Optional[str] = Field(None, description="Nome della famiglia o del cliente")
    address: Optional[str] = Field(None, description="Indirizzo predefinito")
    zone_name: Optional[str] = Field(None, description="Zona o frazione logistica")
    notes: Optional[str] = Field(None, description="Note speciali per i consegnatori")
    is_habitual: bool = Field(default=False, description="Flag per i clienti storici")
    order_history_ids: List[str] = Field(default_factory=list, description="Lista degli ID degli ordini passati")


class Pizza(BaseModel):
    name: str = Field(..., description="Nome della pizza (es. Margherita)")
    size_multiplier: int = Field(default=1, description="Moltiplicatore di spazio/forno: 1 per normale, 3 per famiglia/regina")
    additions: List[str] = Field(default_factory=list, description="Ingredienti aggiunti (es. salamino)")
    removals: List[str] = Field(default_factory=list, description="Ingredienti rimossi (es. senza cipolla)")
    notes: Optional[str] = Field(None, description="Note di preparazione (es. ben cotta)")
    price: float = Field(..., ge=0, description="Prezzo calcolato della pizza incluse aggiunte")


class Order(BaseModel):
    id: str = Field(..., description="Identificativo univoco dell'ordine")
    customer_phone: str = Field(..., description="Riferimento al cliente")
    pizzas: List[Pizza] = Field(..., description="Lista delle pizze ordinate")
    location: Location = Field(..., description="Luogo di consegna")
    promised_time: datetime = Field(..., description="Orario concordato di consegna")
    status: OrderStatus = Field(default=OrderStatus.PENDING, description="Stato attuale dell'ordine")
    total_price: float = Field(..., ge=0, description="Prezzo totale dell'ordine")
    created_at: datetime = Field(default_factory=datetime.now)


class Route(BaseModel):
    id: str = Field(..., description="Identificativo univoco del giro")
    driver_id: Optional[str] = Field(None, description="ID del consegnatore assegnato")
    orders: List[Order] = Field(default_factory=list, description="Ordini inclusi nel giro")
    departure_time: datetime = Field(..., description="Orario di partenza dalla pizzeria")
    estimated_return_time: datetime = Field(..., description="Orario stimato di rientro")
    status: RouteStatus = Field(default=RouteStatus.PLANNED)

    @property
    def total_stops(self) -> int:
        """Calcola il numero di fermate totali per questo giro."""
        return len(self.orders)

    @property
    def total_pizzas_volume(self) -> int:
        """Calcola il volume totale (equivalente in pizze normali) per controllare la capacità della borsa termica."""
        return sum(pizza.size_multiplier for order in self.orders for pizza in order.pizzas)


class Session(BaseModel):
    """Represents an active phone call session for crash recovery."""
    session_id: str = Field(..., description="Unique session identifier (UUID)")
    restaurant_id: int = Field(..., description="Tenant restaurant ID")
    phone_number: Optional[str] = Field(None, description="Caller phone number")
    extracted_entities: dict = Field(default_factory=dict, description="Partial order data extracted so far")
    conversation_state: SessionState = Field(default=SessionState.GREETING)
    started_at: datetime = Field(default_factory=datetime.now)
    last_activity: datetime = Field(default_factory=datetime.now)
