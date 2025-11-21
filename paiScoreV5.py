import datetime
import json
import os
from math import pow


# 1. ACTION_WEIGHTS holds rules for: scoring, decay, permissions, targets, delay penalties
ACTION_WEIGHTS = {
    "LOGIN": {"score": 0.5, "decay": 0.05, "allowed_for": ["common", "advertiser"], "affect_advertiser": False, "delay_factor": 0.50},
    "AD_LIKED": {"score": 1.0, "advertiser_score": 2.0, "decay": 0.03,"allowed_for": ["common"], "affect_advertiser": True, "delay_factor": 0.97},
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
    "RECEIVED_MESSAGE": {"score": 0.5, "decay": 0.03, "allowed_for": ["common", "advertiser"], "affect_advertiser": False},
    "RESPONDED_TO_MESSAGE": {"score": 1.2,"decay": 0.03,"allowed_for": ["advertiser"],"affect_advertiser": False},
    "ADDED_TO_FAVOURITES": {"score": 4.0, "advertiser_score": 1.0, "decay": 0.01,
                            "allowed_for": ["common"], "affect_advertiser": True, "delay_factor": 0.97},
    "VISITED_PROFILE": {"score": 0.4, "advertiser_score": 0.4, "decay": 0.06,
                        "allowed_for": ["common"], "affect_advertiser": True},
    "AD_POSTED_FREE": {"score": 4.0, "decay": 0.02, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "AD_POSTED_PAI": {"score": 8.0, "decay": 0.01, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "AD_POSTED_MONEY": {"score": 15.0, "decay": 0.005, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "RESPONDED_TO_REVIEW": {"score": 1.0, "advertiser_score": 0.5, "decay": 0.02,
                            "allowed_for": ["advertiser"], "affect_advertiser": True, "delay_factor": 0.99},
    "GAVE_RATING": {"score": 1.5, "decay": 0.04, "allowed_for": ["common"], "affect_advertiser": False},
    "RECEIVED_RATING": {"score": 3.5, "decay": 0.02, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "VERIFIED_PROFILE": {"score": 10.0, "decay": 0.0, "allowed_for": ["common", "advertiser"], "affect_advertiser": False},
    "REVIEW_RECEIVED": {"score": 2.0,"decay": 0.02,"allowed_for": ["advertiser"],"affect_advertiser": False},
    "AD_BLOCKED": {"score": -5.0, "decay": 0.0, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "AD_REPORTED": {"score":2.0,"target_score": -6.0, "decay": 0.0, "allowed_for": ["common","advertiser"], "affect_advertiser": True},
    "REPORTED_ADVERTISER": {"score": -20.0, "decay": 0.0, "allowed_for": ["advertiser"], "affect_advertiser": False},
    "INACTIVITY": {"score": -3.0, "decay": 0.0, "allowed_for": ["common", "advertiser"], "affect_advertiser": False}
}

# Badge tiers based on PAI score
BADGE_LEVELS = {
    (0, 29): {"name": "New", "perks": "No PAI coin trade, limited ads"},
    (30, 59): {"name": "Explorer", "perks": "Can view all ads, earn coins"},
    (60, 79): {"name": "Trusted", "perks": "Can trade coins, appear higher in feed"},
    (80, 94): {"name": "Elite", "perks": "Premium ads, faster rewards"},
    (95, 100): {"name": "Ambassador", "perks": "First access, spotlight ads, bonus coins"}
}

MAX_AGE_SCORE_CONTRIBUTION = 20

class UserAction:
    def __init__(self, action_type, date=None, actor=True, delay_days=0, view_seconds=0):
        self.action_type = action_type
        self.date = date or datetime.date.today()
        self.actor = actor
        self.delay_days = delay_days
        self.view_seconds = view_seconds
        self.weights = ACTION_WEIGHTS[action_type]

    def get_effective_score(self, current_date):
        days_old = (current_date - self.date).days
        score_key = "score" if self.actor else "advertiser_score"
        base_score = self.weights.get(score_key, 0)
        decay = self.weights.get("decay", 0)
        delay_factor = self.weights.get("delay_factor", 1.0)

        # Ad visited special multiplier based on view time
        # UserAction now accepts view_seconds parameter.
        # For AD_VISITED, the score is boosted based on how long the user viewed the ad (capped at 2×).
        if self.action_type == "AD_VISITED" and self.view_seconds:
            base_score *= min(2.0, self.view_seconds / 30)

        score = base_score * pow(1 - decay, max(days_old, 0))
        if self.delay_days > 0 and delay_factor < 1.0:
            score *= pow(delay_factor, self.delay_days)

        return score

    def __repr__(self):
        who = "actor" if self.actor else "target"
        return f"Action({self.action_type}, {self.date}, {who}, delay={self.delay_days}, view={self.view_seconds}s)"

class User:
    def __init__(self, name, creation_date, user_type):
        self.name = name
        self.type = user_type
        self.creation_date = creation_date
        self.action_history = []
        self.score = 0
        self.badge = None
        self.age_score_component = 0
        self.last_action_date = None
        self.last_score_update = creation_date  # Only new actions (after the last score update) are considered in scoring.

    def add_action(self, action):
        # Prevents multiple logins per user per day from affecting score.
        if action.action_type == "LOGIN":
            same_day_logins = [a for a in self.action_history if a.action_type == "LOGIN" and a.date == action.date]
            if same_day_logins:
                return  # Already logged in today
        self.action_history.append(action)
        if not self.last_action_date or action.date > self.last_action_date:
            self.last_action_date = action.date

class PaiSystem:
    def __init__(self, history_days=30):
        self.users = {}
        self.history_days = history_days
        self.current_date = datetime.date.today()

    def get_or_create_user(self, name, user_type, creation_date=None):
        if name not in self.users:
            self.users[name] = User(name, creation_date or self.current_date, user_type)
        return self.users[name]

    def _get_badge_for_score(self, score):
        for (min_s, max_s), info in BADGE_LEVELS.items():
            if min_s <= score <= max_s:
                return info
        return BADGE_LEVELS[(0, 29)] if score < 0 else BADGE_LEVELS[(95, 100)]

    def _calculate_age_score(self, user):
        months = (self.current_date.year - user.creation_date.year) * 12 + (self.current_date.month - user.creation_date.month)
        age_years = months / 12.0
        multiplier = 0.5 if age_years >= 8 else 0.4 if age_years >= 5 else 0.3 if age_years >= 2 else 0.15
        user.age_score_component = MAX_AGE_SCORE_CONTRIBUTION * multiplier
        return user.age_score_component

    def update_user_score(self, user_name):
        user = self.users[user_name]
        cutoff = user.last_score_update
        new_actions = [a for a in user.action_history if a.date > cutoff]

        current_score = user.score
        age_score = self._calculate_age_score(user)
        total_effective_score = 0

        for action in new_actions:
            raw_score = action.get_effective_score(self.current_date)
            if raw_score >= 0:
                adjusted = raw_score * ((100 - current_score) / 100)
            else:
                adjusted = raw_score * (current_score / 100)
            total_effective_score += adjusted

        final_score = max(0, min(100, current_score + total_effective_score + age_score))
        user.score = final_score
        user.badge = self._get_badge_for_score(user.score)
        user.last_score_update = self.current_date

        self._log_score_change(user, current_score, final_score, age_score, new_actions)

    def _log_score_change(self, user, old_score, new_score, age_score, actions):
        os.makedirs("score_logs", exist_ok=True)
        log = {
            "date": str(self.current_date),
            "score_before": old_score,
            "score_after": new_score,
            "age_bonus": age_score,
            "actions": [str(a) for a in actions],
        }
        with open(f"score_logs/{user.name}_score_log.json", "a") as f:
            json.dump(log, f)
            f.write("\n")

    def advance_time(self, days=1):
        self.current_date += datetime.timedelta(days=days)
        for name in self.users:
            self.update_user_score(name)

    def print_user_status(self, name):
        user = self.users[name]
        print(f"--- {name} ({user.type}) ---")
        print(f" Score: {user.score:.2f}")
        print(f" Badge: {user.badge['name']} ({user.badge['perks']})")
        print(f" Age Bonus: {user.age_score_component:.2f}")
        print("-------------------------")

def handle_user_action(system, user_name, action_type, user_type="common", creation_date=None, action_date=None,
                        target_user=None, target_user_type="advertiser", delay_days=0, view_seconds=0):
    action_date = action_date or system.current_date
    creation_date = creation_date or action_date

    info = ACTION_WEIGHTS.get(action_type)
    if not info:
        return

    user = system.get_or_create_user(user_name, user_type, creation_date)
    if user.type not in info["allowed_for"]:
        return

    action = UserAction(action_type, action_date, actor=True, delay_days=delay_days, view_seconds=view_seconds)
    user.add_action(action)
    system.update_user_score(user_name)

    if info.get("affect_advertiser") and target_user:
        target = system.get_or_create_user(target_user, target_user_type, creation_date)
        target_action = UserAction(action_type, action_date, actor=False, delay_days=delay_days)
        target.add_action(target_action)
        system.update_user_score(target.name)

def main():
    system = PaiSystem()
    system.current_date = datetime.date(2025, 7, 21)

    handle_user_action(system, "Trupti", "AD_LIKED")
    handle_user_action(system, "Trupti", "COMMENTS")
    handle_user_action(system, "Trupti", "AD_VISITED", view_seconds=45, delay_days=1, target_user="Sai")
    handle_user_action(system, "Trupti", "AD_REPORTED", target_user="Sai")
    handle_user_action(system, "Trupti", "LOGIN")
    handle_user_action(system, "Trupti", "LOGIN")  # Duplicate login should be ignored

    handle_user_action(system, "Sai", "LOGIN", user_type="advertiser")

    system.print_user_status("Trupti")
    system.print_user_status("Sai")

if __name__ == "__main__":
    main()
