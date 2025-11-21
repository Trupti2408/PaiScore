import datetime
import json
import os
from math import pow
from typing import Dict, Any, List

# --- Configuration Constants ---
DB_FILE = "paiscore_db.json"
REDUCTION_LOG_FILE = "paiscore_reduction_log.json"
MAX_AGE_SCORE_CONTRIBUTION = 20
AD_VISIT_MAX_BONUS_SECONDS = 30  # Seconds required for max AD_VISITED score boost (2x)
CONSISTENT_LOGIN_BONUS = 2.0  # Bonus score for consistent login scenario

# 1. ACTION_WEIGHTS holds rules for: scoring, decay, permissions, targets, delay penalties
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
    # Base score applied, boosted by view_seconds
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
    # This is applied on time advance
}

# Badge tiers based on PAI score
BADGE_LEVELS = {
    (0, 29): {"name": "New", "perks": "No PAI coin trade, limited ads"},
    (30, 59): {"name": "Explorer", "perks": "Can view all ads, earn coins"},
    (60, 79): {"name": "Trusted", "perks": "Can trade coins, appear higher in feed"},
    (80, 94): {"name": "Elite", "perks": "Premium ads, faster rewards"},
    (95, 100): {"name": "Ambassador", "perks": "First access, spotlight ads, bonus coins"}
}


# --- Utility Functions for Date Serialization ---
def date_to_str(d: datetime.date) -> str:
    """Converts datetime.date to string for JSON serialization."""
    return d.isoformat()


def str_to_date(s: str) -> datetime.date:
    """Converts string back to datetime.date from JSON deserialization."""
    return datetime.date.fromisoformat(s)


class UserAction:
    """Represents a single user action that affects the PAI score."""

    def __init__(self, action_type, date=None, actor=True, delay_days=0, view_seconds=0):
        self.action_type = action_type
        self.date = date or datetime.date.today()
        self.actor = actor
        self.delay_days = delay_days
        # 4. Add score based on how much time user is checking ad
        self.view_seconds = view_seconds
        self.weights = ACTION_WEIGHTS[action_type]

    def get_effective_score(self, current_date):
        """Calculates the decayed and delayed score contribution."""
        days_old = (current_date - self.date).days
        score_key = "score" if self.actor else "advertiser_score"

        # Check for target score override (e.g., AD_REPORTED)
        if not self.actor and self.weights.get("target_score") is not None:
            base_score = self.weights["target_score"]
        else:
            base_score = self.weights.get(score_key, 0)

        decay = self.weights.get("decay", 0)
        delay_factor = self.weights.get("delay_factor", 1.0)

        # 4. Add score based on how much time user is checking ad use the visit option
        if self.action_type == "AD_VISITED" and self.view_seconds > 0:
            # Boost score based on view time, capped at 2x the base score
            view_multiplier = min(2.0, self.view_seconds / AD_VISIT_MAX_BONUS_SECONDS)
            base_score *= view_multiplier

        score = base_score * pow(1 - decay, max(days_old, 0))
        if self.delay_days > 0 and delay_factor < 1.0:
            score *= pow(delay_factor, self.delay_days)

        return score

    def to_dict(self):
        """Prepares action data for database serialization."""
        return {
            "type": self.action_type,
            "date": date_to_str(self.date),
            "actor": self.actor,
            "delay_days": self.delay_days,
            "view_seconds": self.view_seconds
        }

    @staticmethod
    def from_dict(data: Dict[str, Any]):
        """Creates UserAction from deserialized dictionary."""
        return UserAction(
            action_type=data["type"],
            date=str_to_date(data["date"]),
            actor=data["actor"],
            delay_days=data["delay_days"],
            view_seconds=data.get("view_seconds", 0)
        )

    def __repr__(self):
        who = "actor" if self.actor else "target"
        return f"Action({self.action_type}, {date_to_str(self.date)}, {who}, delay={self.delay_days}, view={self.view_seconds}s)"


class User:
    """Represents a user profile and their PAI score data."""

    def __init__(self, name, creation_date, user_type):
        self.name = name
        self.type = user_type
        self.creation_date = creation_date
        self.action_history: List[UserAction] = []
        self.login_history: List[datetime.date] = []  # 5. Tracking login history
        self.score = 50.0  # Start everyone at a neutral score
        self.badge = None  # Badge is derived/transient, calculated upon load/update/print
        self.age_score_component = 0.0
        self.last_action_date = creation_date
        self.last_score_update = creation_date

    def add_action(self, action: UserAction):
        """Adds action and handles special login scenario."""
        # 5. Track all logins for scenario analysis
        if action.action_type == "LOGIN":
            self.login_history.append(action.date)

        self.action_history.append(action)
        if action.date > self.last_action_date:
            self.last_action_date = action.date

    def get_login_scenario_bonus(self, current_date: datetime.date) -> float:
        """5. Calculates bonus/penalty based on login history (e.g., consistency)."""

        # Look at logins in the last 7 days
        seven_days_ago = current_date - datetime.timedelta(days=7)

        # Filter login history for the last 7 days and convert to unique dates
        recent_logins = [d for d in self.login_history if d >= seven_days_ago and d < current_date]
        unique_login_days = set(recent_logins)

        # Scenario 1: Consistent engagement (logged in on 5 or more distinct days in the last week)
        if len(unique_login_days) >= 5:
            return CONSISTENT_LOGIN_BONUS

        # Scenario 2: Sporadic (Less than 2 logins in the last week) - apply a small penalty
        if len(unique_login_days) < 2 and current_date > seven_days_ago:
            return -0.5

        return 0.0

    def to_dict(self):
        """Prepares user data for database serialization."""
        return {
            "name": self.name,
            "type": self.type,
            "creation_date": date_to_str(self.creation_date),
            "action_history": [a.to_dict() for a in self.action_history],
            "login_history": [date_to_str(d) for d in self.login_history],
            "score": self.score,
            "last_score_update": date_to_str(self.last_score_update),
        }

    @staticmethod
    def from_dict(data: Dict[str, Any]):
        """Creates User from deserialized dictionary."""
        user = User(
            name=data["name"],
            user_type=data["type"],
            creation_date=str_to_date(data["creation_date"])
        )
        user.action_history = [UserAction.from_dict(d) for d in data["action_history"]]
        user.login_history = [str_to_date(s) for s in data.get("login_history", [])]
        user.score = data["score"]
        user.last_score_update = str_to_date(data["last_score_update"])
        # user.badge remains None here, which is why we must calculate it in PaiSystem._load_user_from_db
        return user


class PaiSystem:
    """
    Handles PAI scoring logic and persistence.
    3. Database Integration & 2. Incremental Loading (Simulated via JSON file)
    """

    def __init__(self, history_days=30):
        self.history_days = history_days
        self.current_date = datetime.date.today()
        self.user_data: Dict[str, User] = {}  # In-memory cache for currently loaded users
        self._load_all_user_ids()  # Load list of all known users to simulate DB index

    def _load_all_user_ids(self):
        """Loads all user names (keys) from the simulated DB file."""
        if os.path.exists(DB_FILE):
            with open(DB_FILE, 'r') as f:
                try:
                    all_data = json.load(f)
                    self.all_user_names = list(all_data.keys())
                    return
                except json.JSONDecodeError:
                    print(f"Warning: {DB_FILE} is corrupted. Starting fresh.")
        self.all_user_names = []

    def _save_user_to_db(self, user: User):
        """Simulates saving a single user object to the database (incremental loading/saving)."""
        # Load existing data, update one user, save all back.
        # In a real DB, this would be a single UPDATE/SET operation.
        all_data = {}
        if os.path.exists(DB_FILE):
            with open(DB_FILE, 'r') as f:
                try:
                    all_data = json.load(f)
                except json.JSONDecodeError:
                    pass

        all_data[user.name] = user.to_dict()
        with open(DB_FILE, 'w') as f:
            json.dump(all_data, f, indent=4)

        if user.name not in self.all_user_names:
            self.all_user_names.append(user.name)

    def _load_user_from_db(self, name: str) -> User | None:
        """Simulates loading a single user object from the database."""
        if name in self.user_data:
            return self.user_data[name]  # Check cache first

        if os.path.exists(DB_FILE):
            with open(DB_FILE, 'r') as f:
                try:
                    all_data = json.load(f)
                    if name in all_data:
                        user = User.from_dict(all_data[name])

                        # FIX 3: Calculate the transient badge attribute after loading
                        user.badge = self._get_badge_for_score(user.score)

                        self.user_data[name] = user  # Cache the loaded user
                        return user
                except json.JSONDecodeError:
                    pass
        return None

    def get_or_create_user(self, name, user_type, creation_date=None):
        """Retrieves user from DB or creates a new one."""
        user = self._load_user_from_db(name)
        if not user:
            user = User(name, creation_date or self.current_date, user_type)

            # FIX 2: Set initial badge immediately upon creation
            user.badge = self._get_badge_for_score(user.score)

            self.user_data[name] = user  # Add to cache
            self._save_user_to_db(user)  # Persist new user
        return user

    def _get_badge_for_score(self, score):
        """Determines the badge level based on score."""
        for (min_s, max_s), info in BADGE_LEVELS.items():
            if min_s <= score <= max_s:
                return info
        return BADGE_LEVELS[(0, 29)] if score < 0 else BADGE_LEVELS[(95, 100)]

    def _calculate_age_score(self, user: User) -> float:
        """Calculates score component based on account age."""
        months = (self.current_date.year - user.creation_date.year) * 12 + (
                    self.current_date.month - user.creation_date.month)
        age_years = months / 12.0
        multiplier = 0.5 if age_years >= 8 else 0.4 if age_years >= 5 else 0.3 if age_years >= 2 else 0.15
        user.age_score_component = MAX_AGE_SCORE_CONTRIBUTION * multiplier
        return user.age_score_component

    def update_user_score(self, user_name: str, force_recalc: bool = False):
        """
        Calculates and updates the PAI score for a single user.
        1. Optimized: Only processes actions newer than the last score update.
        """
        user = self._load_user_from_db(user_name)
        if not user: return  # User not found

        # Find new actions since the last update
        cutoff = user.last_score_update
        # Filter for actions newer than the last score update (Incremental Scoring)
        new_actions = [a for a in user.action_history if a.date > cutoff or force_recalc]

        # If no new actions and not a forced recalculation, skip scoring
        if not new_actions and not force_recalc:
            return

        old_score = user.score
        total_effective_score_delta = 0.0

        # Process effective score from new actions
        negative_actions_log: List[str] = []
        for action in new_actions:
            raw_score = action.get_effective_score(self.current_date)
            # Apply adjustment factor: positive scores are harder to gain as score increases,
            # negative scores are harder to lose as score decreases.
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
        # The badge is set here during update
        user.badge = self._get_badge_for_score(user.score)
        user.last_score_update = self.current_date

        # Persist the updated user data
        self._save_user_to_db(user)

    def _log_score_reduction(self, user: User, old_score: float, new_score: float, score_delta: float,
                             negative_actions: List[str], login_bonus: float):
        """6. Logs the specific reasons for a score reduction."""
        os.makedirs("score_logs", exist_ok=True)
        reduction_amount = old_score - new_score

        log_entry = {
            "timestamp": datetime.datetime.now().isoformat(),
            "user_name": user.name,
            "old_paiscore": round(old_score, 2),
            "new_paiscore": round(new_score, 2),
            "reduction_amount": round(reduction_amount, 2),
            "score_change_delta": round(score_delta, 2),  # The sum of all factors
            "breakdown": {
                "negative_actions_impact": round(
                    sum([float(s.split('(')[-1].strip(')')) for s in negative_actions if '(' in s]),
                    2) if negative_actions else 0.0,
                "login_scenario_penalty": round(login_bonus, 2) if login_bonus < 0 else 0.0
            },
            "reason_summary": f"Reduced by {reduction_amount:.2f} due to {len(negative_actions)} negative actions and login scenario impact.",
            "negative_actions_list": negative_actions,
        }

        with open(REDUCTION_LOG_FILE, "a") as f:
            json.dump(log_entry, f)
            f.write("\n")

    def advance_time(self, days=1):
        """Advances time and recalculates scores for all known users."""
        self.current_date += datetime.timedelta(days=days)
        print(f"\n--- Advancing time to {date_to_str(self.current_date)} ---")

        # Apply INACTIVITY penalty for every day passed
        for name in self.all_user_names:
            user = self._load_user_from_db(name)
            if user:
                # Add an INACTIVITY action if the user has not acted since the last update
                if user.last_action_date < self.current_date:
                    inactivity_action = UserAction("INACTIVITY", self.current_date, actor=True)
                    user.add_action(inactivity_action)
                    self._save_user_to_db(user)  # Save the new inactivity action

                self.update_user_score(name, force_recalc=True)  # Force recalculation

    def print_user_status(self, name):
        """Prints the current status of a user (loads from DB if not in cache)."""
        user = self._load_user_from_db(name)
        if not user:
            print(f"Error: User '{name}' not found.")
            return

        # Note: user.badge is now guaranteed to be set during _load_user_from_db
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
    """A wrapper function to simulate an action and trigger scoring."""
    action_date = action_date or system.current_date
    creation_date = creation_date or action_date

    info = ACTION_WEIGHTS.get(action_type)
    if not info:
        print(f"Warning: Unknown action type '{action_type}'")
        return

    # Process Actor's action
    user = system.get_or_create_user(user_name, user_type, creation_date)
    if user.type in info["allowed_for"]:
        action = UserAction(action_type, action_date, actor=True, delay_days=delay_days, view_seconds=view_seconds)
        user.add_action(action)
        system._save_user_to_db(user)  # Save action history update
        system.update_user_score(user_name)

    # Process Target's action (if applicable)
    if info.get("affect_advertiser") and target_user:
        target = system.get_or_create_user(target_user, target_user_type, creation_date)
        target_action = UserAction(action_type, action_date, actor=False, delay_days=delay_days)
        target.add_action(target_action)
        system._save_user_to_db(target)  # Save action history update
        system.update_user_score(target.name)


def main():
    # Clean up previous runs' files for a fresh start
    if os.path.exists(DB_FILE): os.remove(DB_FILE)
    if os.path.exists(REDUCTION_LOG_FILE): os.remove(REDUCTION_LOG_FILE)
    if os.path.exists("score_logs"):
        for f in os.listdir("score_logs"):
            os.remove(os.path.join("score_logs", f))
        os.rmdir("score_logs")

    system = PaiSystem()
    system.current_date = datetime.date(2025, 10, 1)

    print(f"--- Starting PAI System Simulation on {date_to_str(system.current_date)} ---")

    # Initial setup
    handle_user_action(system, "Trupti", "VERIFIED_PROFILE", user_type="common")
    handle_user_action(system, "Sai", "VERIFIED_PROFILE", user_type="advertiser")

    # Day 1 Actions (10-01)
    handle_user_action(system, "Trupti", "LOGIN")
    handle_user_action(system, "Trupti", "AD_VISITED", view_seconds=45, target_user="Sai")  # Score boost (45s > 30s)
    handle_user_action(system, "Trupti", "AD_LIKED", target_user="Sai")

    system.print_user_status("Trupti")
    system.print_user_status("Sai")

    # Advance time to Day 8 (7 days pass)
    system.advance_time(7)

    # Trupti Inactivity Penalty & Sai Gains Score
    system.print_user_status("Trupti")
    system.print_user_status("Sai")

    # Day 8 Actions (10-08) - Trupti is active again, Sai receives negative action
    handle_user_action(system, "Trupti", "LOGIN")
    handle_user_action(system, "Trupti", "AD_REPORTED", target_user="Sai")  # Negative score for Sai (-6.0)

    # Day 8 - Multiple Logins (5. Maintain scenarios)
    handle_user_action(system, "Trupti", "LOGIN", action_date=datetime.date(2025, 10, 2))
    handle_user_action(system, "Trupti", "LOGIN", action_date=datetime.date(2025, 10, 3))
    handle_user_action(system, "Trupti", "LOGIN", action_date=datetime.date(2025, 10, 4))
    handle_user_action(system, "Trupti", "LOGIN", action_date=datetime.date(2025, 10, 5))

    # Trupti should now have a consistent login bonus on the next score update (since 5 unique days in 7 days)
    system.advance_time(1)

    print("\n--- Final Status After Score Reduction/Bonus ---")
    system.print_user_status("Trupti")
    system.print_user_status("Sai")

    print("\n--- Check Score Reduction Log ---")
    if os.path.exists(REDUCTION_LOG_FILE):
        with open(REDUCTION_LOG_FILE, 'r') as f:
            print(f.read())
    else:
        print("No score reductions were logged.")


if __name__ == "__main__":
    main()
