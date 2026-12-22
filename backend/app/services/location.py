"""Location utilities for distance calculation and address coarsening."""

import math
import re
from typing import Optional


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Calculate great-circle distance in kilometers between two lat/lng points."""
    earth_radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return round(earth_radius_km * c, 3)


def coarsen_location(pickup_location: Optional[str]) -> Optional[str]:
    """Return a coarse area/city string without street/house details."""
    if not pickup_location or not pickup_location.strip():
        return None

    text = pickup_location.strip()
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) >= 3:
        return ", ".join(parts[-2:])
    if len(parts) == 2:
        return parts[-1]

    stripped = re.sub(
        r"^\s*(?:flat|apt|apartment|unit|house|no\.?|#)?\s*\d+[a-zA-Z/-]*\s+",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()
    area = stripped if stripped else text
    return f"{area} (approximate area)"
