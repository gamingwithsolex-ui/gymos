"""Deterministic demo gym: 30 realistic Indian-named members with FAKE phone numbers (+91 98765 00xxx),
4 plans, a mix of active / expiring / expired memberships, partial and pending payments, >= 12 months of
backdated joins and payment history. Everything is relative to `rt.clock` today and drawn from a fixed
RNG seed, so a reset reproduces the same shape of data. Rows are written directly (not through
register_member) so history can be backdated; nothing is enqueued for WhatsApp (equivalent to notify=False).

Safety: a demo gym can never send real WhatsApp (the dispatcher forces mock mode for is_demo gyms)
and `reset` only ever touches the one gym it is pointed at, which must be a demo gym."""
from __future__ import annotations

import random
from datetime import date, datetime, time, timedelta

from .. import audit, auth, dates
from ..clock import get_tz, utc_iso
from ..config import random_password
from ..errors import ApiError, Forbidden
from ..validation import mask_phone, normalize_name

SEED = 20260101
DEMO_SLUG = "demo-gym"
DEMO_EMAIL = "demo-owner@gymos.example"
DEMO_PREFIX = "DEMO"

PLANS = (("Monthly", 1, 1500, "Month-to-month membership."),
         ("Quarterly", 3, 4000, "Three months, save Rs 500."),
         ("Half-Yearly", 6, 7000, "Six months of access."),
         ("Annual", 12, 12000, "Best value: twelve months.")
         )

NAMES = ("Aarav Sharma", "Priya Patel", "Rohan Mehta", "Ananya Iyer", "Vikram Singh", "Sneha Reddy", "Arjun Nair",
         "Kavya Menon", "Rahul Verma", "Pooja Desai", "Karthik Subramanian", "Neha Gupta", "Aditya Joshi",
         "Divya Krishnan", "Siddharth Rao", "Meera Kulkarni", "Imran Khan", "Fatima Sheikh", "Harpreet Kaur",
         "Gurpreet Singh", "Deepak Yadav", "Shruti Bansal", "Manish Tiwari", "Lakshmi Narayanan", "Nikhil Chopra",
         "Ritu Agarwal", "Sandeep Patil", "Tanvi Shah", "Varun Malhotra", "Zoya Ansari")

NOTES = ("Prefers morning batch.", "Personal training add-on.", "Knee injury - avoid heavy squats.",
         "Referred by a current member.", "Evening batch, weekdays only.", "Training for a marathon.")

OPTED_OUT = {"Harpreet Kaur", "Manish Tiwari"}

# (expiry offset from today | "new_today" | "renew_today", payment mode, joined N days ago)
SCENARIOS = (
    # exactly two days left
    (2, "paid", 395), (2, "partial", 140), (2, "paid", 55),
    # expiring this week
    (0, "paid", 260), (1, "partial", 190), (3, "paid", 75), (5, "two", 330), (7, "paid", 30),
    # active
    (8, "paid", 22), (12, "paid", 100), (18, "unpaid", 45), (25, "paid", 230), (33, "partial", 160),
    (47, "paid", 300), (62, "paid", 380), (90, "two", 120), (120, "paid", 405), (200, "paid", 430),
    # expired in the last week
    (-1, "paid", 350), (-2, "partial", 210), (-3, "unpaid", 88), (-5, "paid", 270), (-6, "two", 150),
    # expired a while ago
    (-14, "paid", 400), (-25, "paid", 310), (-40, "unpaid", 200), (-75, "paid", 420), (-130, "partial", 390),
    # today's activity
    ("new_today", "partial", 0), ("renew_today", "paid", 240),
)
METHODS = ("cash", "upi", "upi", "upi", "card", "bank_transfer", "cash")


class _Seeder:
    def __init__(self, rt, db, gym: dict):
        self.rt, self.db, self.gym = rt, db, gym
        self.gid = gym["id"]
        self.tz = get_tz(gym["timezone"])
        self.today = rt.clock.today(gym["timezone"])
        self.now = rt.clock.now()
        self.rng = random.Random(SEED)
        self.plans: list[dict] = []

    # --- helpers
    def ts(self, d: date, hour: int, minute: int = 0) -> str:
        """UTC timestamp for a gym-local date/time, never later than 'now'."""
        dt = datetime.combine(d, time(hour, minute), self.tz).astimezone(self.now.tzinfo)
        return utc_iso(min(dt, self.now))

    def reach(self, target_end: date, plan: dict) -> date | None:
        """Start date such that compute_expiry(start, plan) == target_end, or None if impossible."""
        s = dates.add_months(target_end + timedelta(days=1), -plan["duration_count"])
        return s if dates.compute_expiry(s, plan["duration_unit"], plan["duration_count"]) == target_end else None

    def candidates(self, target_end: date, need_after: date | None = None, latest_start: date | None = None):
        out = []
        for p in self.plans:
            s = self.reach(target_end, p)
            if s is None or (latest_start and s > latest_start):
                continue
            out.append((p, s))
        if need_after:
            keep = [c for c in out if c[1] >= need_after]
            out = keep or out
        return out

    # --- plans
    def make_plans(self) -> None:
        now = self.rt.clock.now_iso()
        for name, months, price, desc in PLANS:
            pid = self.db.insert(
                "INSERT INTO plans(gym_id,name,name_key,duration_unit,duration_count,price_paise,description,is_active,created_at,updated_at)"
                " VALUES (?,?,?,?,?,?,?,1,?,?)", (self.gid, name, normalize_name(name), "month", months, price * 100, desc, now, now))
            self.plans.append({"id": pid, "name": name, "duration_unit": "month", "duration_count": months,
                               "price_paise": price * 100})

    # --- one member's life story
    def build(self, idx: int, name: str, scenario: tuple) -> dict:
        rng, today = self.rng, self.today
        offset, pay_mode, age = scenario
        joined_target = today - timedelta(days=age)
        if offset == "new_today":
            plan = self.plans[0]
            start = today
        elif offset == "renew_today":
            plan = rng.choice(self.plans[:2])
            start = today
        else:
            cands = []
            for shift in range(0, 6):       # a target day no plan can hit exactly is nudged earlier (practically never)
                cands = self.candidates(today + timedelta(days=offset - shift), need_after=joined_target, latest_start=today)
                if cands:
                    break
            plan, start = rng.choice(cands)
        end = dates.compute_expiry(start, plan["duration_unit"], plan["duration_count"])
        periods = [(plan, start, end)]
        guard = 0
        while periods[0][1] > joined_target and guard < 16:          # walk back to the join date
            guard += 1
            prev_end = periods[0][1] - timedelta(days=1)
            cands = self.candidates(prev_end)
            if not cands:
                break
            same = [c for c in cands if c[0]["id"] == periods[0][0]["id"]]
            p, s = rng.choice(same if (same and rng.random() < 0.7) else cands)
            periods.insert(0, (p, s, prev_end))
        return {"name": name, "periods": periods, "mode": pay_mode, "offset": offset,
                "joining": periods[0][1], "idx": idx}

    # --- persistence
    def insert_member(self, m: dict, seq: int) -> None:
        rng, db, today = self.rng, self.db, self.today
        code = f"{DEMO_PREFIX}-{seq:04d}"
        periods = m["periods"]
        cur_plan, cur_start, cur_end = periods[-1]
        joining = m["joining"]
        total_fee = sum(p["price_paise"] for p, _, _ in periods)
        pays: list[tuple] = []             # (paid_on, amount, purpose, hour)
        for i, (p, s, _e) in enumerate(periods[:-1]):
            pays.append((min(s + timedelta(days=rng.choice((0, 0, 1))), today), p["price_paise"],
                         "registration" if i == 0 else "renewal", 11))
        cur_purpose = "registration" if len(periods) == 1 else "renewal"
        fee = cur_plan["price_paise"]
        mode = m["mode"]
        due_since = None
        if mode == "paid":
            pays.append((min(cur_start + timedelta(days=rng.choice((0, 0, 1))), today), fee, cur_purpose, 11))
        elif mode == "two":
            first = (fee // 2 // 10000) * 10000 or fee // 2
            pays.append((cur_start, first, cur_purpose, 11))
            pays.append((min(cur_start + timedelta(days=rng.randint(5, 15)), today), fee - first, "balance", 17))
        elif mode == "partial":
            share = rng.choice((0.4, 0.5, 0.6, 0.7))
            part = max(10000, (int(fee * share) // 10000) * 10000)
            part = min(part, fee - 10000)
            pays.append((cur_start, part, cur_purpose, 11))
            due_since = cur_start
        elif mode == "unpaid":
            due_since = cur_start
        paid = sum(a for _, a, _, _ in pays)
        pays.sort(key=lambda x: x[0])
        reg_at = self.ts(joining, 9, 30)
        notes = rng.choice(NOTES) if rng.random() < 0.3 else ""
        opt_in = m["name"] not in OPTED_OUT
        mid = db.insert(
            "INSERT INTO members(gym_id, member_code, full_name, name_key, phone, plan_id, plan_name, joining_date, start_date,"
            " expiry_date, total_fee_paise, paid_paise, status, balance_since, whatsapp_opt_in, opted_out_at, notes, source,"
            " registered_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'demo',?,?)",
            (self.gid, code, m["name"], normalize_name(m["name"]), "+919876500%03d" % (100 + m["idx"]),
             cur_plan["id"], cur_plan["name"], joining.isoformat(), cur_start.isoformat(), cur_end.isoformat(),
             total_fee, paid, dates.membership_state(cur_end, today), due_since.isoformat() if due_since else None,
             int(opt_in), None if opt_in else reg_at, notes, reg_at, self.rt.clock.now_iso()))
        for i, (p, s, e) in enumerate(periods):
            created = self.ts(s, 10) if not (i == len(periods) - 1 and m["offset"] == "renew_today") else self.ts(today, 9, 45)
            db.insert(
                "INSERT INTO membership_periods(gym_id, member_id, plan_id, plan_name, start_date, end_date, fee_paise, kind, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (self.gid, mid, p["id"], p["name"], s.isoformat(), e.isoformat(), p["price_paise"],
                 "registration" if i == 0 else "renewal", created))
        for paid_on, amount, purpose, hour in pays:
            db.insert(
                "INSERT INTO payments(gym_id, member_id, member_code, amount_paise, method, purpose, paid_on, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (self.gid, mid, code, amount, rng.choice(METHODS), purpose, paid_on.isoformat(), self.ts(paid_on, hour)))

    # --- simulated WhatsApp history (never sent: delivery_mode='mock'), so the automation screens are not empty
    def seed_messages(self) -> int:
        from . import messages as msg
        from . import settings
        rng, db, today = self.rng, self.db, self.today
        gym = db.one("SELECT * FROM gyms WHERE id=?", (self.gid,))
        members = db.all("SELECT * FROM members WHERE gym_id=? ORDER BY id", (self.gid,))
        n = 0

        def add(kind, m, key, when: date, hour: int, status="sent", extra=None, error=("", "")):
            nonlocal n
            tkey = msg.template_key_for(kind)
            vars_ = msg.build_variables(self.rt, db, gym, kind, m, extra)
            body = settings.render(settings.get_template_row(self.rt, db, self.gid, tkey)["body"], vars_)
            ts = self.ts(when, hour, rng.randint(0, 40))
            provider = rng.choice(["read", "read", "delivered", "delivered", "sent"]) if status == "sent" else ""
            db.insert(
                "INSERT INTO messages(gym_id, member_id, member_code, recipient_masked, recipient_kind, kind, template_key, idempotency_key,"
                " variables_json, body_preview, status, delivery_mode, attempts, max_attempts, provider_message_id, provider_status,"
                " error_code, error_message, skip_reason, created_at, sent_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,4,?,?,?,?,?,?,?,?)",
                (self.gid, m["id"] if m else None, m["member_code"] if m else "", mask_phone(m["phone"]) if m else mask_phone(gym["owner_phone"]),
                 "member" if m else "owner", kind, tkey, key, __import__("json").dumps(vars_), body, status, "mock" if status in ("sent", "dead") else "",
                 1 if status == "sent" else (4 if status == "dead" else 0), f"mock.{self.gid}.{n}" if status == "sent" else "", provider,
                 error[0], error[1], "opted_out" if status == "skipped" else "", ts, ts if status == "sent" else None, ts))
            n += 1

        failed_left = 2
        for m in members:
            joined = date.fromisoformat(m["joining_date"])
            exp = date.fromisoformat(m["expiry_date"])
            if (today - joined).days <= 45:
                add("welcome", m, f"welcome:{m['id']}", min(joined, today), 10)
            remind_on = exp - timedelta(days=2)
            if remind_on <= today and (today - remind_on).days <= 14:
                add("expiry_reminder", m, f"expiry_reminder:{m['id']}:{m['expiry_date']}", remind_on, 9)
            if exp < today and (today - exp).days <= 14:
                add("expiry_notice", m, f"expiry_notice:{m['id']}:{m['expiry_date']}", exp + timedelta(days=1), 9)
            bal = int(m["total_fee_paise"]) - int(m["paid_paise"])
            if bal > 0 and (today - joined).days >= 4:
                when = min(joined + timedelta(days=3), today)
                key = f"payment_reminder:{m['id']}:{m['balance_since'] or when.isoformat()}:1"
                if failed_left:
                    failed_left -= 1
                    add("payment_reminder", m, key, when, 10, status="dead",
                        error=("131026", "Message undeliverable: this simulated number is not on WhatsApp."))
                else:
                    add("payment_reminder", m, key, when, 10)
        for back in range(1, 8):
            d = today - timedelta(days=back)
            summary = None
            try:
                from . import stats
                summary = stats.daily_summary(self.rt, db, self.gid, d, expiring_window_days=7, recent_expired_days=14)
            except Exception:  # noqa: BLE001  (history is cosmetic; never break seeding)
                continue
            add("daily_report", None, f"daily_report:{self.gid}:{d.isoformat()}", d, 21, extra={"summary": summary})
        return n


def _wipe(db, gym_id: int) -> None:
    for table in ("messages", "payments", "membership_periods", "members", "plans", "automation_runs"):
        db.run(f"DELETE FROM {table} WHERE gym_id=?", (gym_id,))
    db.run("UPDATE gyms SET member_seq=0 WHERE id=?", (gym_id,))


def _create_gym(rt, db) -> dict:
    now = rt.clock.now_iso()
    gid = db.insert(
        "INSERT INTO gyms(slug,name,owner_name,owner_phone,contact_phone,contact_email,address,member_prefix,timezone,is_demo,status,created_at,updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,1,'active',?,?)",
        (DEMO_SLUG, "Iron Pulse Fitness (Demo)", "Demo Owner", "+919876500000", "+919876500001", "hello@ironpulse.example",
         "12 Residency Road, Bengaluru (demo data)", DEMO_PREFIX, "Asia/Kolkata", now, now))
    pw = rt.cfg.demo_password or random_password(24)
    db.insert("INSERT INTO users(gym_id,email,name,password_hash,role,created_at,updated_at) VALUES (?,?,?,?,'gym_owner',?,?)",
              (gid, DEMO_EMAIL, "Demo Owner", auth.hash_password(pw), now, now))
    try:
        from . import settings
    except ImportError:
        settings = None
    if settings is not None:
        settings.init_gym_defaults(rt, db, gid)
    return db.one("SELECT * FROM gyms WHERE id=?", (gid,))


def seed_demo_gym(rt, db, *, reset: bool = False, gym_id: int | None = None) -> int:
    """Create (if needed) and populate the demo gym; returns its id.

    reset=False: no-op when it already has members.   reset=True: wipe THIS demo gym's data and reseed.
    `gym_id` pins the target (the API passes the session's gym); it must be a demo gym."""
    if not rt.cfg.enable_demo:
        raise ApiError("Demo mode is disabled on this server.", code="demo_disabled", status=403)
    with db.tx():
        if gym_id is not None:
            gym = db.one("SELECT * FROM gyms WHERE id=? AND is_demo=1", (gym_id,))
            if not gym:
                raise Forbidden("Only a demo gym can be reset.", code="not_demo_gym")
        else:
            gym = db.one("SELECT * FROM gyms WHERE is_demo=1 ORDER BY id LIMIT 1") or _create_gym(rt, db)
        gid = gym["id"]
        existing = db.scalar("SELECT COUNT(*) FROM members WHERE gym_id=?", (gid,))
        if existing and not reset:
            return gid
        if existing or reset:
            _wipe(db, gid)
        s = _Seeder(rt, db, gym)
        s.make_plans()
        names = list(NAMES)
        s.rng.shuffle(names)
        built = [s.build(i, names[i], sc) for i, sc in enumerate(SCENARIOS)]
        built.sort(key=lambda m: (m["joining"], m["name"]))            # codes follow join order
        for seq, m in enumerate(built, start=1):
            s.insert_member(m, seq)
        db.run("UPDATE gyms SET member_seq=?, updated_at=? WHERE id=?", (len(built), rt.clock.now_iso(), gid))
        sent_history = s.seed_messages()
        audit.record(db, rt, "demo.reset" if reset else "demo.seeded", entity_type="gym", entity_id=gid, gym_id=gid,
                     details={"members": len(built), "plans": len(PLANS), "simulated_messages": sent_history})
    return gid
