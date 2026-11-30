"""Generate organization ledgers with recurring payout cohorts and purchase/refund lifecycles."""

from datetime import UTC, datetime, timedelta
from random import Random

from apps.api.app.graph.store import Case, Event
from scripts.forwarding_cases import RankedCase

PROTOCOL = "business-ledger-v1"
SPLITS = {"train": range(5), "validation": range(5, 8), "test": range(8, 12), "reserve": range(12, 16)}
# Name, payroll share, scheduled cadence, benign cohort change, background payment volume.
FAMILIES = (
    ("weekly-retail", 0.65, 7, 0.16, 3), ("refund-marketplace", 0.20, 14, 0.22, 10),
    ("fortnight-payroll", 0.82, 14, 0.19, 4), ("food-reversals", 0.25, 7, 0.27, 6),
    ("mixed-services", 0.46, 14, 0.30, 5), ("validation-shift", 0.72, 7, 0.32, 7),
    ("validation-partial", 0.26, 14, 0.25, 9), ("validation-dual", 0.44, 14, 0.36, 8),
    ("seasonal-hiring", 0.77, 7, 0.38, 5), ("refund-split-tender", 0.16, 14, 0.38, 12),
    ("salary-provider", 0.70, 14, 0.22, 10), ("marketplace-mixed", 0.44, 7, 0.41, 11),
    ("reserve-payroll", 0.86, 14, 0.36, 5), ("reserve-purchase", 0.17, 7, 0.20, 12),
    ("reserve-mixed", 0.50, 14, 0.41, 9), ("reserve-shift", 0.62, 7, 0.27, 11),
)


def generate_business_split(split: str) -> list[RankedCase]:
    rows = []
    for family in SPLITS[split]:
        for session in range(8):
            rng = Random(930021 + family * 15791 + session * 347)
            queue = f"L{family:02}-{session:02}"
            anchor = datetime(2025, 5, 1, tzinfo=UTC) + timedelta(days=family * 80 + session * 4)
            payroll_share = FAMILIES[family][1] + rng.uniform(-0.1, 0.1)
            labels = [1] * rng.randint(6, 10)
            labels += [0] * (32 - len(labels))
            rng.shuffle(labels)
            for index, label in enumerate(labels):
                payroll = rng.random() < payroll_share
                rows.append(ledger(rng, FAMILIES[family], queue, index, anchor, payroll, label))
    return rows


def ledger(rng: Random, family: tuple, queue: str, index: int,
           day: datetime, payroll: bool, label: int) -> RankedCase:
    name, _, cadence, turnover, volume = family
    prefix = f"{queue}-{index:02}"
    root = f"{prefix}-issuer"
    as_of = day + timedelta(minutes=index * 20)
    width = rng.randint(4, 8)
    existing = [f"{prefix}-u{i}" for i in range(width)]
    newcomers = [f"{prefix}-change{i}" for i in range(width)]
    processor, alternate = f"{prefix}-processor", f"{prefix}-other-processor"
    hidden = []

    def record(kind, source, target, age, amount=None, channel="TRANSFER", status="COMPLETED", arrival=None):
        ts = as_of - timedelta(minutes=age)
        ingest = ts + timedelta(minutes=rng.choice((0, 1, 1, 2, 4, 15)) if arrival is None else arrival)
        hidden.append((Event(f"{prefix}-e{len(hidden):03}", kind, source, target, ts, amount, status, channel), ingest))

    # Sample independent business intents and an intervention before generating observable events.
    visibility = rng.uniform(0.55, 1.0)
    authorization_loss = rng.choice(("routing", "duplicate", "redirect")) if label else "none"
    legitimate_migration = rng.random() < turnover
    diverted = set(rng.sample(range(width), rng.randint(2, min(4, width)))) if label else set()
    normal_shared = rng.random() < 0.48
    public_wifi = rng.random() < 0.29
    for idx, customer in enumerate(existing):
        amount = rng.randint(10, 70) * (100_000 if payroll else 20_000)
        recipient = customer
        when = rng.randint(57, 260)
        route_changes = legitimate_migration and rng.random() < 0.55
        ordinary_destination = alternate if route_changes else processor
        earlier_qty = 0
        if payroll:
            for period in (1, 2):
                if rng.random() < visibility:
                    historical_age = period * cadence * 1440 + rng.randint(20, 180)
                    historical_amount = round(amount * rng.uniform(0.80, 1.12))
                    record("transaction", root, customer, historical_age, historical_amount, "PAYROLL")
                    if normal_shared and rng.random() < 0.75:
                        record("transaction", customer, processor, historical_age - rng.randint(10, 90),
                               historical_amount // 2)
            if (idx in diverted and authorization_loss == "redirect") or (idx not in diverted and route_changes):
                recipient = newcomers[idx]
        else:
            for order in range(rng.randint(1, 3)):
                prior_amount = round(amount * rng.uniform(0.82, 1.58))
                if rng.random() < visibility:
                    record("transaction", customer, root, when + rng.randint(160, 14400),
                           prior_amount, "PURCHASE")
                    earlier_qty += prior_amount
            if (idx in diverted and authorization_loss == "redirect") or (idx not in diverted and rng.random() < turnover / 3):
                recipient = newcomers[idx]

        value = round(amount * rng.uniform(0.38, 0.92)) if not payroll else amount
        channel = "PAYROLL" if payroll else "REFUND"
        if rng.random() < 0.18:
            record("transaction", root, recipient, when + 6, value, channel, "FAILED")
        record("transaction", root, recipient, when, value, channel)
        if (idx in diverted and authorization_loss == "duplicate" and rng.random() < 0.7
                or idx not in diverted and rng.random() < 0.13):
            # Small authorized corrections and larger repeats overlap in amount.
            ratio = rng.uniform(0.35, 1.05) if idx in diverted else rng.uniform(0.08, 0.92)
            record("transaction", root, recipient, when - rng.randint(2, 20), round(value * ratio), channel)
        downstream = idx in diverted or normal_shared or rng.random() < 0.64
        if downstream:
            sketchy = idx in diverted and rng.random() < 0.67
            destination = alternate if sketchy else ordinary_destination
            elapsed = rng.randint(5, 105) if sketchy else rng.randint(4, 135)
            if rng.random() < 0.13:
                elapsed = -rng.randint(1, 30)
            record("transaction", recipient, destination, when - elapsed,
                   round(value * rng.uniform(0.2, 1.03)), status=rng.choices(
                       ("COMPLETED", "PENDING", "FAILED"), (88, 7, 5),
                   )[0])
        if not payroll and earlier_qty and rng.random() < 0.28:
            record("transaction", recipient, processor, when + rng.randint(20, 70), value // 3)

        device_suffix = "kiosk" if (idx in diverted and rng.random() < 0.55
                                    or legitimate_migration and rng.random() < 0.38) else f"dev-{idx}"
        record("device_event", recipient, f"{prefix}-{device_suffix}", when + rng.randint(-9, 25))
        if public_wifi:
            record("ip_event", recipient, f"{prefix}-wifi", when + rng.randint(-8, 11))

    for other in range(volume):
        record("transaction", f"{prefix}-customer{other}", root, rng.randint(12, 360),
               rng.randint(10, 40) * 17_000, "PURCHASE")
    record("transaction", root, f"{prefix}-arrived-late", 3, 310_000, arrival=12)
    record("transaction", root, f"{prefix}-occurs-later", -5, 180_000)
    observed = tuple(event for event, ingest in hidden if event.ts <= as_of and ingest <= as_of)
    case = Case(prefix, "Hồ sơ sổ giao dịch", root, "", as_of, observed,
                account_kinds=((root, "merchant"), (processor, "settlement"), (alternate, "settlement")))
    return RankedCase(case, label, name, queue, None if label else ("payroll" if payroll else "refund"))
