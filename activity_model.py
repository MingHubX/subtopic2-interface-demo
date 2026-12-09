"""Bounded, discrete-window Hawkes-driven online sessions, in minutes.

Independent adaptation of POSIM's endogenous excitation and circadian rhythm.
An online session is neither an impression nor a publication. Each user can be
online once per window; exact piecewise-hour integrated hazards give Bernoulli
probabilities. This is not an exact continuous-time Hawkes event simulator.
"""

import math
import random

VERSION = "hawkes-circadian-online-1"
MODE = "hawkes_circadian_v1"
DEFAULTS = {"baseline_sessions_per_day": 2.0, "excitation_strength": 0.4,
            "excitation_half_life_minutes": 60.0, "circadian_strength": 0.7, "start_hour": 8}
# Uncalibrated local-clock factors adapted from the POSIM example configuration.
CURVE = (.4, .3, .2, .2, .2, .3, .5, .7, .9, 1., 1., .95,
         .85, .8, .85, .9, .95, 1., 1.1, 1.15, 1.2, 1.2, 1.1, .8)


class ActivityScheduler:
    def __init__(self, profiles, parameters, seed):
        self.profiles = profiles
        self.parameters = dict(parameters)
        self.rng = random.SystemRandom() if seed is None else random.Random(f"{seed}:hawkes-online-v1")
        self.time = 0.0
        self.mass = 0.0
        self.beta = math.log(2) / parameters["excitation_half_life_minutes"]

    def record_publications(self, elapsed_minutes, count):
        if elapsed_minutes < self.time or count < 0:
            raise ValueError("publication cannot precede the committed activity time")
        self.mass *= math.exp(-self.beta * (elapsed_minutes - self.time))
        self.time = float(elapsed_minutes)
        self.mass += count

    def integrate(self, start, end):
        if start < self.time or end <= start:
            raise ValueError("activity windows must be chronological and non-empty")
        p = self.parameters
        mass = self.mass * math.exp(-self.beta * (start - self.time))
        left = start
        base = excitation = circadian_minutes = 0.0
        while left < end:
            absolute = p["start_hour"] * 60 + left
            hour = int(math.floor(absolute / 60))
            right = min(end, (hour + 1) * 60 - p["start_hour"] * 60)
            factor = 1 - p["circadian_strength"] + p["circadian_strength"] * CURVE[hour % 24]
            dt = right - left
            circadian_minutes += factor * dt
            base += factor * p["baseline_sessions_per_day"] * dt / 1440.0
            remaining = mass * math.exp(-self.beta * dt)
            excitation += factor * p["excitation_strength"] * (mass - remaining) / max(1, len(self.profiles))
            mass = remaining
            left = right
        return {"baseline_hazard": base, "excitation_hazard": excitation,
                "circadian_factor": circadian_minutes / (end - start),
                "remaining_mass": mass}

    def sample(self, start, end, step):
        signals = self.integrate(start, end)
        total = signals["baseline_hazard"] + signals["excitation_hazard"]
        probabilities = {uid: -math.expm1(-self.profiles[uid]["activity_level"] * total)
                         for uid in sorted(self.profiles)}
        active = [uid for uid, probability in probabilities.items() if self.rng.random() < probability]
        self.mass = signals.pop("remaining_mass")
        self.time = float(end)
        clock = (self.parameters["start_hour"] * 60 + end) % 1440
        return {"step": step, "elapsed_minutes": end,
                "clock_hour": clock / 60, "online_user_ids": active,
                "online_users": len(active), "expected_online_users": math.fsum(probabilities.values()),
                "excitation_mass": self.mass, **signals}
