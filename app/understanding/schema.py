"""What Gemini returns for every message. See section 4 of docs/PLAN.md."""

from typing import Literal

from pydantic import BaseModel, Field

Language = Literal["en", "hi", "mr"]
Mode = Literal["any", "bus", "metro", "train"]
Service = Literal[
    "hospital", "police", "fire_station", "pharmacy", "toilet", "atm", "petrol", "all"
]
Day = Literal[
    "today",
    "tomorrow",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
]
Interest = Literal["beach", "temple", "religious", "museum", "nature", "market", "history", "kids"]
Intent = Literal[
    "next_arrival",
    "plan_trip",
    "itinerary",
    "sights",
    "track",
    "nearest_stop",
    "set_reminder",
    "my_reminders",
    "service_alert",
    "privacy",
    "delete_data",
    "help",
    "out_of_scope",
]


class When(BaseModel):
    type: Literal["now", "depart_at", "arrive_by", "later"]
    value: str | None = Field(description="24-hour HH:MM, or null when type is now or later")
    day: Day | None = Field(default=None, description="Only if they named a day")


class Visit(BaseModel):
    place: str = Field(description="Place name only, without case endings")
    minutes: int | None = Field(
        default=None, description="How long they stay, if they said it. 0 to leave the place out"
    )


class Query(BaseModel):
    heard: str | None = Field(description="Voice notes only: the exact words spoken. Else null")
    language: Language
    intent: Intent
    origin: str | None = Field(description="Place name only, without case endings")
    destination: str | None = Field(description="Place name only, without case endings")
    via: str | None = Field(description="A place they want to go through on the way")
    mode: Mode
    service: Service | None = Field(
        default=None, description="Only when they look for one of these nearby"
    )
    route: str | None = Field(description="Bus route number or line name, if the user gave one")
    time: When
    minutes_before: int | None = Field(
        default=None, description="Reminders only: how long before the departure, if they said it"
    )
    stops: list[Visit] = Field(
        default_factory=list, description="Itinerary only: the places to visit, as they said them"
    )
    in_order: bool = Field(
        default=False, description="Itinerary only: they said which place comes first"
    )
    interest: Interest | None = Field(
        default=None, description="Sights and itinerary only: the type of places they want to see"
    )
    minutes_free: int | None = Field(
        default=None,
        description="Sights and itinerary only: how long they have, if they said it. "
        "Half a day is 240, not 720. A whole day is 480",
    )
    follow_up: bool = Field(description="True if it only makes sense with the previous question")


class VoiceQuery(Query):
    """The same, but the transcript is required, because we show users what we heard."""

    heard: str = Field(description="The exact words spoken, in the script of that language")
