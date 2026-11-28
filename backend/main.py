from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from math import ceil
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from optimizer import calculate_interruptions, optimize_schedule


ENERGY_CHARTS_BASE_URL = "https://api.energy-charts.info"
NEXT_DAY_ENDPOINT = "/v2/price_next_day"
PRICE_ENDPOINT = "/v2/price"
BIDDING_ZONE = "DE-LU"
LOCAL_TIMEZONE = ZoneInfo("Europe/Berlin")

CACHE_TTL_SECONDS = 15 * 60
HTTP_TIMEOUT_SECONDS = 20.0

FRONTEND_ORIGINS = [
    "http://localhost:4200",
    "http://127.0.0.1:4200",
    "http://localhost:8080",
    "http://127.0.0.1:8080",
    "https://victorious-smoke-018405803.3.azurestaticapps.net",
]


app = FastAPI(
    title="EV Charging Planner API",
    version="1.1.0",
    description=(
        "EV charging optimization using DE-LU day-ahead prices "
        "from Energy-Charts. Falls die Preise für morgen noch nicht "
        "verfügbar sind, werden die verbleibenden Preise des aktuellen "
        "Tages verwendet."
    ),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


class OptimizationRequest(BaseModel):
    energyKwh: float = Field(gt=0, le=200)
    chargingPowerKw: float = Field(gt=0, le=350)
    providerMarkupCt: float = Field(ge=0, le=100)
    optimizationMethod: str
    departureTime: str
    maxInterruptions: int = Field(ge=0, le=20)


_cache_lock = asyncio.Lock()

_price_cache: dict[str, dict[str, Any]] = {
    "next-day": {
        "payload": None,
        "stored_at": None,
    },
    "current-day": {
        "payload": None,
        "stored_at": None,
    },
}


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "service": "EV Charging Planner API",
        "status": "running",
    }


@app.get("/health")
async def health() -> dict[str, str]:
    return {
        "status": "healthy",
        "service": "EV Charging Planner API",
    }


def cache_is_fresh(cache_key: str) -> bool:
    stored_at = _price_cache[cache_key].get("stored_at")

    if stored_at is None:
        return False

    age_seconds = (
        datetime.now(timezone.utc) - stored_at
    ).total_seconds()

    return age_seconds < CACHE_TTL_SECONDS


def get_cached_payload(
    cache_key: str,
    data_status: str,
    message: str | None = None,
) -> dict[str, Any] | None:
    payload = _price_cache[cache_key].get("payload")

    if payload is None:
        return None

    result = dict(payload)
    result["dataStatus"] = data_status

    if message:
        result["message"] = message

    return result


def save_cache(
    cache_key: str,
    payload: dict[str, Any],
) -> None:
    _price_cache[cache_key]["payload"] = payload
    _price_cache[cache_key]["stored_at"] = datetime.now(
        timezone.utc
    )


def detect_price_series_id(
    api_payload: dict[str, Any],
) -> str:
    descriptors = api_payload.get("series", [])

    preferred_ids = {
        "price",
        "day_ahead_price",
        "day-ahead-price",
        "value",
    }

    for descriptor in descriptors:
        series_id = str(descriptor.get("id", ""))

        if series_id.lower() in preferred_ids:
            return series_id

    for descriptor in descriptors:
        series_id = str(descriptor.get("id", ""))
        unit = str(
            descriptor.get(
                "unit",
                api_payload.get("unit", ""),
            )
        )

        if "eur/mwh" in unit.lower():
            return series_id

    for point in api_payload.get("data", []):
        values = point.get("values", {})

        if isinstance(values, dict):
            for key, value in values.items():
                if isinstance(value, (int, float)):
                    return str(key)

    raise ValueError(
        "No numeric price series was found in the Energy-Charts response."
    )


def extract_license_info(
    api_payload: dict[str, Any],
) -> str:
    attributes = api_payload.get("attributes", {})

    candidates = [
        api_payload.get("license_info"),
        api_payload.get("license"),
        attributes.get("license_info"),
        attributes.get("license"),
    ]

    for candidate in candidates:
        if candidate:
            return str(candidate)

    return (
        "CC BY 4.0; source: Bundesnetzagentur | SMARD.de; "
        "provided unchanged by Energy-Charts.info"
    )


def convert_eur_mwh_to_ct_kwh(
    price_eur_mwh: float,
) -> float:
    return round(price_eur_mwh / 10.0, 4)


def parse_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(
        value.replace("Z", "+00:00")
    )

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=LOCAL_TIMEZONE)

    return parsed.astimezone(LOCAL_TIMEZONE)


def transform_energy_charts_response(
    api_payload: dict[str, Any],
    data_status: str,
    source_mode: str,
    only_future_slots: bool = False,
) -> dict[str, Any]:
    series_id = detect_price_series_id(api_payload)
    now_local = datetime.now(LOCAL_TIMEZONE)
    prices: list[dict[str, Any]] = []

    for point in api_payload.get("data", []):
        values = point.get("values", {})
        raw_price = values.get(series_id)

        if raw_price is None:
            continue

        timestamp_value = (
            point.get("timestamp")
            or point.get("time")
            or point.get("datetime")
        )

        if timestamp_value is None:
            continue

        parsed_timestamp = parse_timestamp(
            str(timestamp_value)
        )

        if only_future_slots:
            interval_end = parsed_timestamp.timestamp() + (15 * 60)

            if interval_end <= now_local.timestamp():
                continue

        slot = (
            parsed_timestamp.hour * 4
            + parsed_timestamp.minute // 15
        )

        prices.append(
            {
                "slot": slot,
                "time": parsed_timestamp.strftime("%H:%M"),
                "timestamp": parsed_timestamp.isoformat(),
                "priceEurMwh": round(float(raw_price), 4),
                "priceCt": convert_eur_mwh_to_ct_kwh(
                    float(raw_price)
                ),
            }
        )

    prices.sort(key=lambda item: int(item["slot"]))

    if not prices:
        raise ValueError(
            "Energy-Charts returned no usable price slots."
        )

    attributes = api_payload.get("attributes", {})
    delivery_date = attributes.get("delivery_date")

    if not delivery_date:
        delivery_date = prices[0]["timestamp"][:10]

    endpoint = (
        NEXT_DAY_ENDPOINT
        if source_mode == "next-day"
        else PRICE_ENDPOINT
    )

    result: dict[str, Any] = {
        "generatedAt": api_payload.get("generated_at"),
        "deliveryDate": delivery_date,
        "availableFrom": api_payload.get("available_from"),
        "availableUntil": api_payload.get("available_until"),
        "timezone": api_payload.get(
            "timezone",
            "Europe/Berlin",
        ),
        "resolution": api_payload.get("resolution"),
        "intervalMinutes": api_payload.get(
            "interval_minutes",
            15,
        ),
        "unitOriginal": api_payload.get(
            "unit",
            "EUR/MWh",
        ),
        "unitDisplay": "ct/kWh",
        "biddingZone": api_payload.get(
            "bidding_zone",
            BIDDING_ZONE,
        ),
        "dataStatus": data_status,
        "sourceMode": source_mode,
        "source": {
            "provider": "Energy-Charts.info",
            "organization": "Fraunhofer ISE",
            "originalDataSource": (
                "Bundesnetzagentur | SMARD.de"
            ),
            "license": extract_license_info(api_payload),
            "licenseUrl": (
                "https://creativecommons.org/licenses/by/4.0/"
            ),
            "apiEndpoint": (
                f"{ENERGY_CHARTS_BASE_URL}{endpoint}"
            ),
        },
        "prices": prices,
    }

    if source_mode == "current-day":
        result["message"] = (
            "Die Day-Ahead-Preise für morgen sind noch nicht verfügbar. "
            "Es werden die verbleibenden Preise des aktuellen Tages verwendet."
        )

    return result


async def request_energy_charts(
    endpoint: str,
    params: dict[str, str],
) -> httpx.Response:
    url = f"{ENERGY_CHARTS_BASE_URL}{endpoint}"

    async with httpx.AsyncClient(
        timeout=HTTP_TIMEOUT_SECONDS
    ) as client:
        return await client.get(
            url,
            params=params,
            headers={
                "User-Agent": "EV-Charging-Planner/1.1"
            },
        )


async def fetch_next_day_curve() -> dict[str, Any]:
    if cache_is_fresh("next-day"):
        cached = get_cached_payload(
            "next-day",
            "cache-fresh",
        )

        if cached is not None:
            return cached

    response = await request_energy_charts(
        NEXT_DAY_ENDPOINT,
        {
            "bzn": BIDDING_ZONE,
        },
    )

    if response.status_code == 404:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tomorrow's prices are not yet published.",
        )

    if response.status_code == 429:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "message": "Energy-Charts rate limit reached.",
                "retryAfterSeconds": response.headers.get(
                    "Retry-After",
                    "60",
                ),
            },
            headers={
                "Retry-After": response.headers.get(
                    "Retry-After",
                    "60",
                )
            },
        )

    response.raise_for_status()

    transformed = transform_energy_charts_response(
        api_payload=response.json(),
        data_status="live",
        source_mode="next-day",
    )

    save_cache("next-day", transformed)
    return transformed


async def fetch_current_day_curve() -> dict[str, Any]:
    if cache_is_fresh("current-day"):
        cached = get_cached_payload(
            "current-day",
            "today-cache-fresh",
            (
                "Die Preise für morgen sind noch nicht verfügbar. "
                "Es werden die verbleibenden Preise des aktuellen Tages verwendet."
            ),
        )

        if cached is not None:
            return cached

    today = datetime.now(LOCAL_TIMEZONE).date().isoformat()

    response = await request_energy_charts(
        PRICE_ENDPOINT,
        {
            "bzn": BIDDING_ZONE,
            "start": today,
            "end": today,
        },
    )

    if response.status_code == 429:
        cached = get_cached_payload(
            "current-day",
            "today-cache-stale",
            (
                "Die Preisquelle begrenzt momentan die Anzahl der Abfragen. "
                "Es werden zwischengespeicherte Restpreise des aktuellen Tages verwendet."
            ),
        )

        if cached is not None:
            return cached

        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "message": "Energy-Charts rate limit reached.",
                "retryAfterSeconds": response.headers.get(
                    "Retry-After",
                    "60",
                ),
            },
            headers={
                "Retry-After": response.headers.get(
                    "Retry-After",
                    "60",
                )
            },
        )

    response.raise_for_status()

    transformed = transform_energy_charts_response(
        api_payload=response.json(),
        data_status="today-live",
        source_mode="current-day",
        only_future_slots=True,
    )

    save_cache("current-day", transformed)
    return transformed


async def fetch_planning_prices(
    force_refresh: bool = False,
) -> dict[str, Any]:
    async with _cache_lock:
        if force_refresh:
            _price_cache["next-day"]["stored_at"] = None
            _price_cache["current-day"]["stored_at"] = None

        try:
            return await fetch_next_day_curve()

        except HTTPException as exc:
            if exc.status_code not in {
                status.HTTP_404_NOT_FOUND,
                status.HTTP_429_TOO_MANY_REQUESTS,
            }:
                raise

            try:
                return await fetch_current_day_curve()

            except HTTPException:
                cached_next = get_cached_payload(
                    "next-day",
                    "cache-stale",
                    (
                        "Die Preisquelle ist momentan nicht erreichbar. "
                        "Es werden zwischengespeicherte Preise verwendet."
                    ),
                )

                if cached_next is not None:
                    return cached_next

                raise

        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            cached_next = get_cached_payload(
                "next-day",
                "cache-stale",
            )

            if cached_next is not None:
                return cached_next

            try:
                return await fetch_current_day_curve()

            except Exception as fallback_exc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=(
                        "Energy-Charts could not be reached and no cached "
                        "price curve is available."
                    ),
                ) from fallback_exc

        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=(
                    "The Energy-Charts response could not be processed."
                ),
            ) from exc


@app.get("/api/dayahead")
async def dayahead(
    response: Response,
    refresh: bool = False,
) -> dict[str, Any]:
    result = await fetch_planning_prices(
        force_refresh=refresh
    )

    response.headers["Cache-Control"] = "public, max-age=300"
    return result


def departure_slot_from_time(
    departure_time: str,
) -> int:
    try:
        hour_text, minute_text = departure_time.split(":")
        hour = int(hour_text)
        minute = int(minute_text)

    except (ValueError, AttributeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="departureTime must use the format HH:MM.",
        ) from exc

    if (
        hour < 0
        or hour > 23
        or minute not in {0, 15, 30, 45}
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "departureTime must be a valid 15-minute time."
            ),
        )

    return hour * 4 + minute // 15


def calculate_energy_and_cost(
    selected_slots: list[dict[str, Any]],
    requested_energy_kwh: float,
    charging_power_kw: float,
    provider_markup_ct: float,
) -> tuple[float, float, float]:
    remaining_energy = requested_energy_kwh
    delivered_energy = 0.0
    total_cost = 0.0
    maximum_slot_energy = charging_power_kw * 0.25

    for slot in selected_slots:
        if remaining_energy <= 0:
            break

        slot_energy = min(
            maximum_slot_energy,
            remaining_energy,
        )

        effective_price_ct = (
            float(slot["priceCt"])
            + provider_markup_ct
        )

        total_cost += (
            effective_price_ct / 100.0
        ) * slot_energy

        delivered_energy += slot_energy
        remaining_energy -= slot_energy

    missing_energy = max(
        0.0,
        requested_energy_kwh - delivered_energy,
    )

    return (
        round(delivered_energy, 3),
        round(missing_energy, 3),
        round(total_cost, 2),
    )


@app.post("/api/optimize")
async def optimize(
    request: OptimizationRequest,
) -> dict[str, Any]:
    market_data = await fetch_planning_prices()
    all_prices = market_data["prices"]
    departure_slot = departure_slot_from_time(
        request.departureTime
    )

    available_prices = [
        price
        for price in all_prices
        if int(price["slot"]) < departure_slot
    ]

    if not available_prices:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "No charging slots are available before the selected "
                "departure time."
            ),
        )

    energy_per_full_slot = request.chargingPowerKw * 0.25
    quarters_needed = max(
        1,
        ceil(
            request.energyKwh / energy_per_full_slot
        ),
    )
    selectable_quarters = min(
        quarters_needed,
        len(available_prices),
    )

    selected = optimize_schedule(
        prices=available_prices,
        method=request.optimizationMethod,
        quarters_needed=selectable_quarters,
        max_interruptions=request.maxInterruptions,
    )

    selected = sorted(
        selected,
        key=lambda item: int(item["slot"]),
    )

    if not selected:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No feasible charging schedule was found.",
        )

    actual_interruptions = calculate_interruptions(
        selected
    )

    (
        delivered_energy,
        missing_energy,
        estimated_cost,
    ) = calculate_energy_and_cost(
        selected_slots=selected,
        requested_energy_kwh=request.energyKwh,
        charging_power_kw=request.chargingPowerKw,
        provider_markup_ct=request.providerMarkupCt,
    )

    return {
        "optimizationMethod": request.optimizationMethod,
        "energyKwh": round(request.energyKwh, 3),
        "deliveredEnergyKwh": delivered_energy,
        "missingEnergyKwh": missing_energy,
        "chargingFeasible": missing_energy < 0.001,
        "chargingPowerKw": request.chargingPowerKw,
        "providerMarkupCt": request.providerMarkupCt,
        "departureTime": request.departureTime,
        "maxInterruptions": request.maxInterruptions,
        "actualInterruptions": actual_interruptions,
        "quartersNeeded": quarters_needed,
        "quartersSelected": len(selected),
        "estimatedCostEuro": estimated_cost,
        "startTime": selected[0]["time"],
        "endTime": selected[-1]["time"],
        "selectedSlots": selected,
        "prices": all_prices,
        "marketData": {
            "deliveryDate": market_data.get("deliveryDate"),
            "biddingZone": market_data.get("biddingZone"),
            "dataStatus": market_data.get("dataStatus"),
            "sourceMode": market_data.get("sourceMode"),
            "source": market_data.get("source"),
        },
    }
