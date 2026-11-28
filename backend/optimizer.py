from typing import Any, Callable, Dict, List, Tuple


PriceSlot = Dict[str, Any]
StateKey = Tuple[int, int, bool]
StateValue = Tuple[float, Tuple[int, ...]]


def calculate_interruptions(slots: List[PriceSlot]) -> int:
    """Count gaps between contiguous charging blocks."""
    if len(slots) <= 1:
        return 0

    ordered_slots = sorted(slots, key=lambda item: int(item["slot"]))
    interruptions = 0

    for index in range(1, len(ordered_slots)):
        previous_slot = int(ordered_slots[index - 1]["slot"])
        current_slot = int(ordered_slots[index]["slot"])

        if current_slot != previous_slot + 1:
            interruptions += 1

    return interruptions


def calculate_cost(
    slots: List[PriceSlot],
    charging_power: float,
    markup: float,
) -> float:
    """Calculate costs assuming full power for every selected quarter-hour."""
    energy_per_slot_kwh = charging_power * 0.25
    total_cost_euro = 0.0

    for slot in slots:
        effective_price_ct = float(slot["priceCt"]) + markup
        total_cost_euro += (
            effective_price_ct / 100.0 * energy_per_slot_kwh
        )

    return round(total_cost_euro, 2)


def _is_better_candidate(
    candidate: StateValue,
    existing: StateValue,
) -> bool:
    candidate_score, candidate_indices = candidate
    existing_score, existing_indices = existing

    return (
        round(candidate_score, 10),
        candidate_indices,
    ) < (
        round(existing_score, 10),
        existing_indices,
    )


def _store_state(
    states: Dict[StateKey, StateValue],
    key: StateKey,
    candidate: StateValue,
) -> None:
    existing = states.get(key)

    if existing is None or _is_better_candidate(candidate, existing):
        states[key] = candidate


def _optimize_with_block_limit(
    prices: List[PriceSlot],
    quarters_needed: int,
    max_interruptions: int,
    slot_cost: Callable[[PriceSlot], float],
    block_start_penalty: float = 0.0,
) -> List[PriceSlot]:
    """Select the required slots while strictly limiting charging blocks."""
    if quarters_needed <= 0 or not prices:
        return []

    ordered_prices = sorted(prices, key=lambda item: int(item["slot"]))
    selectable_quarters = min(quarters_needed, len(ordered_prices))
    max_blocks = min(max_interruptions + 1, selectable_quarters)

    states: Dict[StateKey, StateValue] = {
        (0, 0, False): (0.0, ())
    }

    for price_index, price_slot in enumerate(ordered_prices):
        next_states: Dict[StateKey, StateValue] = {}

        for state_key, state_value in states.items():
            selected_count, block_count, previous_selected = state_key
            current_score, selected_indices = state_value

            skip_key: StateKey = (
                selected_count,
                block_count,
                False,
            )
            skip_value: StateValue = (
                current_score,
                selected_indices,
            )
            _store_state(
                states=next_states,
                key=skip_key,
                candidate=skip_value,
            )

            if selected_count >= selectable_quarters:
                continue

            starts_new_block = not previous_selected
            new_block_count = block_count + (1 if starts_new_block else 0)

            if new_block_count > max_blocks:
                continue

            additional_score = float(slot_cost(price_slot))
            if starts_new_block:
                additional_score += block_start_penalty

            take_key: StateKey = (
                selected_count + 1,
                new_block_count,
                True,
            )
            take_value: StateValue = (
                current_score + additional_score,
                selected_indices + (price_index,),
            )
            _store_state(
                states=next_states,
                key=take_key,
                candidate=take_value,
            )

        states = next_states

    candidates = []

    for state_key, state_value in states.items():
        selected_count, block_count, _ = state_key

        if selected_count == selectable_quarters:
            score, indices = state_value
            candidates.append((round(score, 10), block_count, indices))

    if not candidates:
        return []

    _, _, best_indices = min(candidates)
    selected = [ordered_prices[index] for index in best_indices]
    selected = sorted(selected, key=lambda item: int(item["slot"]))

    if calculate_interruptions(selected) > max_interruptions:
        raise RuntimeError(
            "Optimizer produced more charging interruptions than permitted."
        )

    return selected


def lowest_cost_schedule(
    prices: List[PriceSlot],
    quarters_needed: int,
    max_interruptions: int,
) -> List[PriceSlot]:
    return _optimize_with_block_limit(
        prices=prices,
        quarters_needed=quarters_needed,
        max_interruptions=max_interruptions,
        slot_cost=lambda slot: float(slot["priceCt"]),
        block_start_penalty=0.0,
    )


def balanced_schedule(
    prices: List[PriceSlot],
    quarters_needed: int,
    max_interruptions: int,
) -> List[PriceSlot]:
    return _optimize_with_block_limit(
        prices=prices,
        quarters_needed=quarters_needed,
        max_interruptions=max_interruptions,
        slot_cost=lambda slot: float(slot["priceCt"]),
        block_start_penalty=2.0,
    )


def early_finish_schedule(
    prices: List[PriceSlot],
    quarters_needed: int,
    max_interruptions: int,
) -> List[PriceSlot]:
    if quarters_needed <= 0 or not prices:
        return []

    ordered_prices = sorted(prices, key=lambda item: int(item["slot"]))
    selectable_quarters = min(quarters_needed, len(ordered_prices))
    return ordered_prices[:selectable_quarters]


def optimize_schedule(
    prices: List[PriceSlot],
    method: str,
    quarters_needed: int,
    max_interruptions: int,
) -> List[PriceSlot]:
    if max_interruptions < 0:
        raise ValueError("max_interruptions must not be negative.")

    normalized_method = method.strip().lower()

    if normalized_method == "lowest-cost":
        selected = lowest_cost_schedule(
            prices=prices,
            quarters_needed=quarters_needed,
            max_interruptions=max_interruptions,
        )
    elif normalized_method == "balanced":
        selected = balanced_schedule(
            prices=prices,
            quarters_needed=quarters_needed,
            max_interruptions=max_interruptions,
        )
    elif normalized_method == "early-finish":
        selected = early_finish_schedule(
            prices=prices,
            quarters_needed=quarters_needed,
            max_interruptions=max_interruptions,
        )
    else:
        raise ValueError(
            "Unknown optimization method. Expected lowest-cost, balanced or early-finish."
        )

    selected = sorted(selected, key=lambda item: int(item["slot"]))

    if calculate_interruptions(selected) > max_interruptions:
        raise RuntimeError(
            "The optimization result violates maxInterruptions."
        )

    return selected
