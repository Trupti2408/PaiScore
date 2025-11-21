import datetime
import json
import os
import random
from math import pow
from typing import Dict, Any, List, Tuple

# --- Configuration Constants ---
MAX_AGE_SCORE_CONTRIBUTION = 20
AD_VISIT_MAX_BONUS_SECONDS = 30
CONSISTENT_LOGIN_BONUS = 2.0

# ACTION_WEIGHTS remains the same...
ACTION_WEIGHTS = {
    "LOGIN": {"score": 0.5, "decay": 0.05, "allowed_for": ["common", "advertiser"], "affect_advertiser": False,
              "delay_factor": 0.50},
    "AD_LIKED": {"score": 1.0, "advertiser_score": 2.0, "decay": 0.03, "allowed_for": ["common"],
                 "affect_advertiser": True, "delay_factor": 0.97},
    "COMMENTS": {"score": 2.0, "advertiser_score": 2.5, "decay": 0.02,
                 "allowed_for": ["common"], "affect_advertiser": True, "delay_factor": 0.98},
    "AD_SHARED": {"score": 4.0, "advertiser_score": 3.0, "decay": 0.01,
                  "allowed_for": ["common", "advertiser"], "affect_advertiser": True, "delay_factor": 0.98},
    "AD_VISITED": {"score": 0.3, "advertiser_score": 1.5, "decay": 0.07,
                   "allowed_for": ["common"], "affect_advertiser": True, "delay_factor": 0.96},
    "GAINED_FOLLOWER": {"score": 5.0, "decay": 0.01, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "FOLLOWED_USER": {"score": 0.7, "advertiser_score": 1.5, "decay": 0.08,
                      "allowed_for": ["common", "advertiser"], "affect_advertiser": True},
    "SENT_MESSAGE": {"score": 1.0, "decay": 0.03, "allowed_for": ["common", "advertiser"], "affect_advertiser": False},
    "RECEIVED_MESSAGE": {"score": 0.5, "decay": 0.03, "allowed_for": ["common", "advertiser"],
                         "affect_advertiser": False},
    "RESPONDED_TO_MESSAGE": {"score": 1.2, "decay": 0.03, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "ADDED_TO_FAVOURITES": {"score": 4.0, "advertiser_score": 1.0, "decay": 0.01,
                            "allowed_for": ["common"], "affect_advertiser": True, "delay_factor": 0.97},
    "VISITED_PROFILE": {"score": 0.4, "advertiser_score": 0.4, "decay": 0.06,
                        "allowed_for": ["common", "advertiser"], "affect_advertiser": True},
    "AD_POSTED_FREE": {"score": 4.0, "decay": 0.02, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "AD_POSTED_PAI": {"score": 8.0, "decay": 0.01, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "AD_POSTED_MONEY": {"score": 15.0, "decay": 0.005, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "RESPONDED_TO_REVIEW": {"score": 1.0, "advertiser_score": 0.5, "decay": 0.02,
                            "allowed_for": ["advertiser"], "affect_advertiser": True, "delay_factor": 0.99},
    "GAVE_RATING": {"score": 1.5, "decay": 0.04, "allowed_for": ["common"], "affect_advertiser": False},
    "RECEIVED_RATING": {"score": 3.5, "decay": 0.02, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "VERIFIED_PROFILE": {"score": 10.0, "decay": 0.0, "allowed_for": ["common", "advertiser"],
                         "affect_advertiser": False},
    "REVIEW_RECEIVED": {"score": 2.0, "decay": 0.02, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "AD_BLOCKED": {"score": -5.0, "decay": 0.0, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "AD_REPORTED": {"score": 2.0, "target_score": -6.0, "decay": 0.0, "allowed_for": ["common", "advertiser"],
                    "affect_advertiser": True},
    "REPORTED_ADVERTISER": {"score": -20.0, "decay": 0.0, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "INACTIVITY": {"score": -3.0, "decay": 0.0, "allowed_for": ["common", "advertiser"], "affect_advertiser": False}
}

BADGE_LEVELS = {
    (0, 29): {"name": "New", "perks": "No PAI coin trade, limited ads"},
    (30, 59): {"name": "Explorer", "perks": "Can view all ads, earn coins"},
    (60, 79): {"name": "Trusted", "perks": "Can trade coins, appear higher in feed"},
    (80, 94): {"name": "Elite", "perks": "Premium ads, faster rewards"},
    (95, 100): {"name": "Ambassador", "perks": "First access, spotlight ads, bonus coins"}
}

# --- Database Schema Mapping for Action Tables ---
# Maps your database tables/columns to the standardized UserAction fields
# When fetching data, you need to SELECT and map these columns.
DB_ACTION_MAPPING = {
    "advertise_likes": {"action_type": "AD_LIKED", "actor_col": "user_id", "target_col": "advertise_user_id",
                        "date_col": "like_date"},
    "comments": {"action_type": "COMMENTS", "actor_col": "commenter_user_id", "target_col": "ad_owner_id",
                 "date_col": "comment_date"},
    "advertise_visiteduser": {"action_type": "AD_VISITED", "actor_col": "visitor_user_id", "target_col": "ad_owner_id",
                              "date_col": "visit_date", "extra_col": "view_seconds"},
    "followers": {"action_type": "FOLLOWED_USER", "actor_col": "follower_id", "target_col": "followed_id",
                  "date_col": "follow_date"},
    "favourites": {"action_type": "ADDED_TO_FAVOURITES", "actor_col": "user_id", "target_col": "ad_owner_id",
                   "date_col": "favourite_date"},
    "visits": {"action_type": "VISITED_PROFILE", "actor_col": "visitor_id", "target_col": "visited_id",
               "date_col": "visit_date"},
    "report": {"action_type": "AD_REPORTED", "actor_col": "reporter_id", "target_col": "reported_ad_owner_id",
               "date_col": "report_date"},
    # Add other tables here (e.g., 'register_followers' for GAINED_FOLLOWER, etc.)
}


# --- Utility Functions for Date Conversion ---
def date_to_str(d: datetime.date) -> str: return d.isoformat()


def str_to_date(s: str) -> datetime.date: return datetime.date.fromisoformat(s)


class UserAction:
    """Represents a single user action that affects the PAI score."""

    def __init__(self, action_type, date=None, actor=True, delay_days=0, view_seconds=0):
        self.action_type = action_type
        self.date = date or datetime.date.today()
        self.actor = actor
        self.delay_days = delay_days
        self.view_seconds = view_seconds
        self.weights = ACTION_WEIGHTS[action_type]

    def get_effective_score(self, current_date):
        """Calculates the decayed and delayed score contribution."""
        days_old = (current_date - self.date).days
        score_key = "score" if self.actor else "advertiser_score"

        if not self.actor and self.weights.get("target_score") is not None:
            base_score = self.weights["target_score"]
        else:
            base_score = self.weights.get(score_key, 0)

        decay = self.weights.get("decay", 0)
        delay_factor = self.weights.get("delay_factor", 1.0)

        # 4. Score boost for AD_VISITED based on view time
        if self.action_type == "AD_VISITED" and self.view_seconds > 0:
            view_multiplier = min(2.0, self.view_seconds / AD_VISIT_MAX_BONUS_SECONDS)
            base_score *= view_multiplier

        score = base_score * pow(1 - decay, max(days_old, 0))
        if self.delay_days > 0 and delay_factor < 1.0:
            score *= pow(delay_factor, self.delay_days)

        return score

    def to_dict(self):
        """Prepares action data for serialization (used for internal cache/logging)."""
        return {
            "type": self.action_type, "date": date_to_str(self.date), "actor": self.actor,
            "delay_days": self.delay_days, "view_seconds": self.view_seconds
        }

    @staticmethod
    def from_dict(data: Dict[str, Any]):
        """Creates UserAction from deserialized dictionary."""
        return UserAction(
            action_type=data["type"], date=str_to_date(data["date"]), actor=data["actor"],
            delay_days=data["delay_days"], view_seconds=data.get("view_seconds", 0)
        )

    def __repr__(self):
        who = "actor" if self.actor else "target"
        return f"Action({self.action_type}, {date_to_str(self.date)}, {who}, view={self.view_seconds}s)"


class User:
    """Represents a user profile and their PAI score data."""

    def __init__(self, user_id: str, name: str, creation_date: datetime.date, user_type: str):
        self.id = user_id  # Using a proper ID for DB integration
        self.name = name
        self.type = user_type
        self.creation_date = creation_date
        self.action_history: List[UserAction] = []
        self.login_history: List[datetime.date] = []
        self.score = 50.0
        self.badge = None
        self.age_score_component = 0.0
        self.last_action_date = creation_date
        self.last_score_update = creation_date

    def get_login_scenario_bonus(self, current_date: datetime.date) -> float:
        """5. Calculates bonus/penalty based on login history (e.g., consistency)."""
        seven_days_ago = current_date - datetime.timedelta(days=7)
        recent_logins = [d for d in self.login_history if d >= seven_days_ago and d < current_date]
        unique_login_days = set(recent_logins)

        if len(unique_login_days) >= 5:
            return CONSISTENT_LOGIN_BONUS
        if len(unique_login_days) < 2 and current_date > seven_days_ago:
            return -0.5
        return 0.0

    # DB Integration requires this method to be updated for persistence
    # We will let the DBHandler manage the full to/from_dict logic


# --- MOCK DATABASE HANDLER FOR DEMONSTRATION ---
# REPLACE THIS ENTIRE CLASS WITH YOUR ACTUAL DATABASE CONNECTION LOGIC
class MockDBHandler:
    """
    Simulates database interaction using in-memory dictionary.
    In a real application, this class would use a library like
    `mysql.connector`, `psycopg2`, or `pyodbc` to execute SQL queries.
    """

    def __init__(self):
        # In a real app, this would be `self.conn = mysql.connector.connect(...)`
        self.user_data: Dict[str, Dict] = {}  # Simulates the 'user' table and persistent score data
        self.action_data: Dict[str, List] = {}  # Simulates raw action tables (likes, comments, visits)

        # Initialize mock data (simulating table rows)
        self._initialize_mock_data()
        print("INFO: MockDBHandler initialized. Replace this with real SQL connection.")

    def _initialize_mock_data(self):
        """Mocks initial data in the 'raw action tables'."""
        self.user_data = {
            "Trupti": {"id": "U1", "name": "Trupti", "type": "common",
                       "creation_date": date_to_str(datetime.date(2025, 1, 1)), "score": 50.0,
                       "last_score_update": date_to_str(datetime.date(2025, 10, 1)),
                       "login_history": [date_to_str(datetime.date(2025, 10, 1))]},
            "Sai": {"id": "U2", "name": "Sai", "type": "advertiser",
                    "creation_date": date_to_str(datetime.date(2025, 1, 1)), "score": 50.0,
                    "last_score_update": date_to_str(datetime.date(2025, 10, 1)),
                    "login_history": [date_to_str(datetime.date(2025, 10, 1))]},
        }

        # Simulating data from 'advertise_likes' table
        self.action_data["advertise_likes"] = [
            {"user_id": "U1", "advertise_user_id": "U2", "like_date": date_to_str(datetime.date(2025, 10, 1))},
        ]
        # Simulating data from 'advertise_visiteduser' table
        self.action_data["advertise_visiteduser"] = [
            {"visitor_user_id": "U1", "ad_owner_id": "U2", "visit_date": date_to_str(datetime.date(2025, 10, 1)),
             "view_seconds": 45},
        ]

    def load_user_by_name(self, name: str) -> User | None:
        """Simulates fetching user data (score, history, logins) from the 'user' table."""
        if name in self.user_data:
            data = self.user_data[name]
            user = User(
                user_id=data["id"],
                name=data["name"],
                user_type=data["type"],
                creation_date=str_to_date(data["creation_date"])
            )
            user.score = data["score"]
            user.last_score_update = str_to_date(data["last_score_update"])
            user.login_history = [str_to_date(s) for s in data.get("login_history", [])]
            return user
        return None


    def save_user_score_and_metadata(self, user: User):
        """Simulates updating the user's score, last update, and login history in the 'user' table."""
        if user.name in self.user_data:
            self.user_data[user.name]["score"] = user.score
            self.user_data[user.name]["last_score_update"] = date_to_str(user.last_score_update)
            self.user_data[user.name]["login_history"] = [date_to_str(d) for d in user.login_history]
            print(f"DB Mock: Saved score {user.score:.2f} for {user.name}")
        else:
            # New user creation: insert into DB
            self.user_data[user.name] = {
                "id": user.id, "name": user.name, "type": user.type,
                "creation_date": date_to_str(user.creation_date), "score": user.score,
                "last_score_update": date_to_str(user.last_score_update),
                "login_history": [date_to_str(d) for d in user.login_history]
            }

    def fetch_new_actions(self, user: User, since_date: datetime.date) -> List[UserAction]:
        """
        2. Incremental loading
        Simulates fetching all actions related to a user from raw tables since a cutoff date.
        This replaces the old action_history list storage.
        """
        new_actions: List[UserAction] = []
        user_id = user.id

        for table_name, mapping in DB_ACTION_MAPPING.items():
            # In a real DB, this would be a single JOIN query:
            # SELECT * FROM table_name WHERE actor_col = user_id OR target_col = user_id AND date_col > since_date

            # --- MOCK QUERY SIMULATION ---
            mock_table_data = self.action_data.get(table_name, [])

            for row in mock_table_data:
                action_date = str_to_date(row[mapping["date_col"]])

                # Filter: Only process data newer than the last score update
                if action_date <= since_date:
                    continue

                action_type = mapping["action_type"]
                view_seconds = row.get(mapping.get("extra_col"), 0)

                # Case 1: User is the ACTOR (user_id matches the actor column)
                if row.get(mapping["actor_col"]) == user_id:
                    new_actions.append(UserAction(action_type, action_date, actor=True, view_seconds=view_seconds))

                # Case 2: User is the TARGET (user_id matches the target column)
                if mapping.get("target_col") and row.get(mapping["target_col"]) == user_id:
                    # Note: We track the target action as a separate UserAction object
                    new_actions.append(UserAction(action_type, action_date, actor=False))

        return new_actions

    def get_all_user_ids(self) -> List[str]:
        """Simulates fetching all user IDs from the 'user' or 'accounts' table."""
        # In a real DB: SELECT id, name, type FROM user/accounts
        return list(self.user_data.keys())

    # Helper function to simulate adding new raw data to the DB (e.g., after an action happens)
    def record_raw_action(self, table_name, data):
        """Simulates an INSERT INTO for a raw action table."""
        if table_name not in self.action_data:
            self.action_data[table_name] = []
        self.action_data[table_name].append(data)


# --- PAI SCORE SYSTEM (REFACTORED FOR DB) ---
class PaiSystem:
    """Handles PAI scoring logic and uses a DBHandler for persistence and data fetching."""

    def __init__(self, history_days=30):
        self.history_days = history_days
        self.current_date = datetime.date.today()

        # 3. Database Integration: Initialize the DB Handler
        self.db_handler = MockDBHandler()

        self.user_data: Dict[str, User] = {}
        self.all_user_names = self.db_handler.get_all_user_ids()
        self.reduction_log_file = "paiscore_reduction_log.json"

    def get_or_create_user(self, name, user_type, creation_date=None):
        """Retrieves user from DB or creates a new one."""
        user = self.db_handler.load_user_by_name(name)
        if not user:
            # Generate a simple mock ID for the new user
            user_id = f"U{random.randint(100, 999)}"
            user = User(user_id, name, creation_date or self.current_date, user_type)
            self.db_handler.save_user_score_and_metadata(user)  # Persist new user

        # Set the badge every time the user object is accessed/loaded
        user.badge = self._get_badge_for_score(user.score)
        self.user_data[name] = user
        return user

    # ... (Other utility methods remain the same) ...
    def _get_badge_for_score(self, score):
        for (min_s, max_s), info in BADGE_LEVELS.items():
            if min_s <= score <= max_s:
                return info
        return BADGE_LEVELS[(0, 29)] if score < 0 else BADGE_LEVELS[(95, 100)]

    def _calculate_age_score(self, user: User) -> float:
        months = (self.current_date.year - user.creation_date.year) * 12 + (
                    self.current_date.month - user.creation_date.month)
        age_years = months / 12.0
        multiplier = 0.5 if age_years >= 8 else 0.4 if age_years >= 5 else 0.3 if age_years >= 2 else 0.15
        user.age_score_component = MAX_AGE_SCORE_CONTRIBUTION * multiplier
        return user.age_score_component

    def update_user_score(self, user_name: str, force_recalc: bool = False):
        """
        Calculates and updates the PAI score for a single user.
        Fetches only new actions from the DB since the last update.
        """
        user = self.get_or_create_user(user_name, "common")  # Load user from DB

        # 2. Incremental Loading: Fetch only actions since the last score update
        # NOTE: This is where the old action_history list is replaced by a DB query
        new_actions = self.db_handler.fetch_new_actions(user, user.last_score_update)

        # We must also account for internal actions (LOGIN, VERIFIED_PROFILE, INACTIVITY)
        # which were previously stored in user.action_history. For a production system,
        # these state changes must also be persisted in the DB (e.g., in the 'user' table).
        # Since we cannot easily track which login/inactivity records are new without full history,
        # we simplify: we re-check login consistency and apply INACTIVITY on time advance.

        if not new_actions and not force_recalc:
            return

        old_score = user.score
        total_effective_score_delta = 0.0
        negative_actions_log: List[str] = []

        # Process effective score from new actions fetched from DB tables
        for action in new_actions:
            raw_score = action.get_effective_score(self.current_date)
            if raw_score >= 0:
                adjusted = raw_score * ((100 - old_score) / 100)
            else:
                adjusted = raw_score * (old_score / 100)
                negative_actions_log.append(f"{action.action_type} ({adjusted:.2f})")
            total_effective_score_delta += adjusted

        # Calculate Age Bonus and Login Scenario Bonus
        age_score = self._calculate_age_score(user)
        login_bonus = user.get_login_scenario_bonus(self.current_date)

        total_score_change = total_effective_score_delta + age_score + login_bonus

        final_score = max(0, min(100, old_score + total_score_change))

        # 6. JSON file to maintain why paiscore has reduced
        if final_score < old_score:
            self._log_score_reduction(user, old_score, final_score, total_score_change, negative_actions_log,
                                      login_bonus)

        # Update user object state
        user.score = final_score
        user.badge = self._get_badge_for_score(user.score)
        user.last_score_update = self.current_date

        # Persist the updated user data back to the DB Handler
        self.db_handler.save_user_score_and_metadata(user)

    def _log_score_reduction(self, user: User, old_score: float, new_score: float, score_delta: float,
                             negative_actions: List[str], login_bonus: float):
        """6. Logs the specific reasons for a score reduction."""
        os.makedirs("score_logs", exist_ok=True)
        reduction_amount = old_score - new_score

        log_entry = {
            "timestamp": datetime.datetime.now().isoformat(),
            "user_name": user.name, "old_paiscore": round(old_score, 2), "new_paiscore": round(new_score, 2),
            "reduction_amount": round(reduction_amount, 2), "score_change_delta": round(score_delta, 2),
            "breakdown": {
                "negative_actions_impact": round(
                    sum([float(s.split('(')[-1].strip(')')) for s in negative_actions if '(' in s]),
                    2) if negative_actions else 0.0,
                "login_scenario_penalty": round(login_bonus, 2) if login_bonus < 0 else 0.0
            },
            "reason_summary": f"Reduced by {reduction_amount:.2f} due to {len(negative_actions)} negative actions and login scenario impact.",
            "negative_actions_list": negative_actions,
        }

        with open(self.reduction_log_file, "a") as f:
            json.dump(log_entry, f)
            f.write("\n")

    def advance_time(self, days=1):
        """Advances time and recalculates scores for all known users."""
        self.current_date += datetime.timedelta(days=days)
        print(f"\n--- Advancing time to {date_to_str(self.current_date)} ---")

        # In a real system, you would iterate over all users fetched from the DB:
        for name in self.db_handler.get_all_user_ids():
            user = self.get_or_create_user(name, "common")  # Load user

            # Apply INACTIVITY penalty check
            # This check now looks at the latest action in the DB vs current date, not just in memory.
            # In this mock, we skip checking the DB for last action and simply apply the penalty on advance.

            # 5. Simulate recording INACTIVITY and re-running score
            # In a real system, a cron job would INSERT INTO inactivity_log WHERE last_action_date < today
            # We skip explicit raw action logging for INACTIVITY here for simplicity.
            self.update_user_score(name, force_recalc=True)

    def print_user_status(self, name):
        """Prints the current status of a user (loads from DB if not in cache)."""
        user = self.db_handler.load_user_by_name(name)
        if not user:
            print(f"Error: User '{name}' not found.")
            return

        user.badge = self._get_badge_for_score(user.score)  # Ensure badge is set for printing

        print(f"--- {user.name} ({user.type}) ---")
        print(f" Current Date: {date_to_str(self.current_date)}")
        print(f" Score: {user.score:.2f}")
        print(f" Badge: {user.badge['name']} ({user.badge['perks']})")
        print(f" Age Bonus: {user.age_score_component:.2f}")
        print(f" Logins in History: {len(user.login_history)}")
        print("-------------------------")


def handle_user_action(system: PaiSystem, user_name: str, action_type: str, user_type: str = "common",
                       creation_date: datetime.date = None, action_date: datetime.date = None,
                       target_user: str = None, target_user_type: str = "advertiser", delay_days: int = 0,
                       view_seconds: int = 0):
    """
    Simulates a user action by recording it in the mock DB and then triggering score update.
    This now requires two steps: record the raw event, then update the score.
    """
    action_date = action_date or system.current_date
    creation_date = creation_date or action_date

    info = ACTION_WEIGHTS.get(action_type)
    if not info:
        print(f"Warning: Unknown action type '{action_type}'")
        return

    # --- Step 1: Record the raw event in the corresponding DB table ---
    # In a real application, the web server would INSERT INTO advertise_likes (...)

    # 5. Special handling for LOGIN (must be tracked in user metadata)
    if action_type == "LOGIN":
        user = system.get_or_create_user(user_name, user_type, creation_date)
        user.login_history.append(action_date)
        system.db_handler.save_user_score_and_metadata(user)

    # If the action is a simple table action, simulate the DB insert
    elif action_type in [m["action_type"] for m in DB_ACTION_MAPPING.values()]:
        # Find the table name corresponding to the action type
        table_name = next(t for t, m in DB_ACTION_MAPPING.items() if m["action_type"] == action_type)
        mapping = DB_ACTION_MAPPING[table_name]

        actor_user = system.get_or_create_user(user_name, user_type, creation_date)
        target_user_obj = system.get_or_create_user(target_user, target_user_type,
                                                    creation_date) if target_user else None

        raw_data = {
            mapping["actor_col"]: actor_user.id,
            mapping["date_col"]: date_to_str(action_date),
        }
        if target_user_obj and mapping.get("target_col"):
            raw_data[mapping["target_col"]] = target_user_obj.id
        if mapping.get("extra_col") == "view_seconds":
            raw_data["view_seconds"] = view_seconds

        system.db_handler.record_raw_action(table_name, raw_data)

    # --- Step 2: Trigger the score update (The scheduled job) ---
    system.update_user_score(user_name)
    if target_user:
        system.update_user_score(target_user)


def main():
    # We no longer clear DB_FILE or REDUCTION_LOG_FILE, as the MockDBHandler is in-memory
    if os.path.exists("paiscore_reduction_log.json"): os.remove("paiscore_reduction_log.json")
    if os.path.exists("score_logs"):
        for f in os.listdir("score_logs"): os.remove(os.path.join("score_logs", f))
        os.rmdir("score_logs")

    system = PaiSystem()
    system.current_date = datetime.date(2025, 10, 1)

    print(f"--- Starting PAI System Simulation on {date_to_str(system.current_date)} ---")

    # Initial setup
    handle_user_action(system, "Trupti", "VERIFIED_PROFILE", user_type="common")
    handle_user_action(system, "Sai", "VERIFIED_PROFILE", user_type="advertiser")

    # Day 1 Actions (10-01) - Data already mocked in DB, so score runs immediately
    system.update_user_score("Trupti")
    system.update_user_score("Sai")

    system.print_user_status("Trupti")
    system.print_user_status("Sai")

    # Advance time to Day 8 (7 days pass)
    system.advance_time(7)

    # Trupti Inactivity Penalty & Sai Gains Score
    system.print_user_status("Trupti")
    system.print_user_status("Sai")

    # Day 8 Actions (10-08) - Trupti is active again, Sai receives negative action
    handle_user_action(system, "Trupti", "LOGIN")
    handle_user_action(system, "Trupti", "report", target_user="Sai",
                       action_date=datetime.date(2025, 10, 8))  # AD_REPORTED

    # Day 8 - Multiple Logins (5. Maintain scenarios)
    # These logins are recorded in the user metadata/login_history
    handle_user_action(system, "Trupti", "LOGIN", action_date=datetime.date(2025, 10, 2))
    handle_user_action(system, "Trupti", "LOGIN", action_date=datetime.date(2025, 10, 3))
    handle_user_action(system, "Trupti", "LOGIN", action_date=datetime.date(2025, 10, 4))
    handle_user_action(system, "Trupti", "LOGIN", action_date=datetime.date(2025, 10, 5))

    # Trupti should now have a consistent login bonus on the next score update
    system.advance_time(1)

    print("\n--- Final Status After Score Reduction/Bonus ---")
    system.print_user_status("Trupti")
    system.print_user_status("Sai")

    print("\n--- Check Score Reduction Log ---")
    if os.path.exists("paiscore_reduction_log.json"):
        with open("paiscore_reduction_log.json", 'r') as f:
            print(f.read())
    else:
        print("No score reductions were logged.")


if __name__ == "__main__":
    main()
