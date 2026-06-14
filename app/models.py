from datetime import date, datetime, timezone
from sqlalchemy import Column, Integer, String, Float, DateTime, Date, ForeignKey
from sqlalchemy.orm import relationship
from app import db


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class UserSettings(db.Model):
    __tablename__ = "user_settings"

    id = Column(Integer, primary_key=True)
    hevy_api_key_encrypted = Column(String, nullable=True)
    bodyweight_kg = Column(Float, nullable=True)
    max_hr_override = Column(Integer, nullable=True)
    timezone = Column(String, nullable=False, default="Europe/Ljubljana")
    age = Column(Integer, nullable=True)
    resting_hr = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=_now)


class Workout(db.Model):
    __tablename__ = "workouts"

    id = Column(Integer, primary_key=True)
    hevy_id = Column(String, unique=True, nullable=False)
    title = Column(String, nullable=False)
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=False)
    synced_at = Column(DateTime, nullable=False)

    sets = relationship("ExerciseSet", back_populates="workout", cascade="all, delete-orphan")


class ExerciseSet(db.Model):
    __tablename__ = "sets"

    id = Column(Integer, primary_key=True)
    workout_id = Column(Integer, ForeignKey("workouts.id"), nullable=False)
    exercise_name = Column(String, nullable=False)
    muscle_group = Column(String, nullable=False)
    weight_kg = Column(Float, nullable=False)
    reps = Column(Integer, nullable=False)
    rpe = Column(Float, nullable=True)
    set_type = Column(String, nullable=False)

    workout = relationship("Workout", back_populates="sets")


class Run(db.Model):
    __tablename__ = "runs"

    id = Column(Integer, primary_key=True)
    source_filename = Column(String, nullable=False)
    file_hash = Column(String, unique=True, nullable=False)
    start_time = Column(DateTime, nullable=False)
    duration_s = Column(Float, nullable=False)
    distance_m = Column(Float, nullable=False)
    avg_hr = Column(Float, nullable=True)
    max_hr = Column(Float, nullable=True)
    elevation_gain_m = Column(Float, nullable=True)
    load = Column(Float, nullable=True)


class DailyLoad(db.Model):
    __tablename__ = "daily_load"

    date = Column(Date, primary_key=True)
    lift_tonnage_kg = Column(Float, nullable=False, default=0.0)
    lift_tonnage_legs = Column(Float, nullable=False, default=0.0)
    lift_sets_total = Column(Integer, nullable=False, default=0)
    lift_sets_legs = Column(Integer, nullable=False, default=0)
    run_load = Column(Float, nullable=False, default=0.0)
    combined_load = Column(Float, nullable=False, default=0.0)


class UnknownExercise(db.Model):
    __tablename__ = "unknown_exercises"

    id = Column(Integer, primary_key=True)
    exercise_name = Column(String, unique=True, nullable=False)
    first_seen_at = Column(DateTime, default=_now)
