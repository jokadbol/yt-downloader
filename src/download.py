import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone


@dataclass
class Download:

    format: str
    quality: str
    download_path: str
    data: dict
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    id: str = field(default_factory=lambda: uuid.uuid4().hex)

    # Convert this object into a dictionary for JSON serialization
    def to_dict(self):
        return asdict(self)

    # Reconstruct a Download object from a saved dictionary
    @classmethod
    def from_dict(cls, data):
        return cls(**data)
