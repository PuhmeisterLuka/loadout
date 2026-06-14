import time
from typing import Iterator

import requests

from app.config import (
    HEVY_BASE_URL,
    HEVY_WORKOUTS_ENDPOINT,
    HEVY_PAGE_SIZE,
    HEVY_TIMEOUT_S,
    HEVY_MAX_RETRIES,
    HEVY_RETRY_BACKOFF_S,
)


class HevyApiError(Exception):
    pass


class HevyAuthError(HevyApiError):
    pass


class WorkoutSource:
    def fetch_all_workouts(self) -> Iterator[dict]:
        raise NotImplementedError


class HevyClient(WorkoutSource):
    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._session = requests.Session()
        self._session.headers.update({"api-key": api_key})

    def fetch_all_workouts(self) -> Iterator[dict]:
        page = 1
        while True:
            data = self._fetch_page(page)
            workouts = data.get("workouts")
            if not isinstance(workouts, list):
                raise HevyApiError("Malformed response: missing workouts list")

            for workout in workouts:
                if isinstance(workout, dict):
                    yield workout

            page_count = data.get("page_count", 1)
            if not isinstance(page_count, int) or page >= page_count:
                break
            page += 1

    def _fetch_page(self, page: int) -> dict:
        url = HEVY_BASE_URL + HEVY_WORKOUTS_ENDPOINT
        params = {"page": page, "pageSize": HEVY_PAGE_SIZE}

        for attempt in range(HEVY_MAX_RETRIES):
            try:
                response = self._session.get(url, params=params, timeout=HEVY_TIMEOUT_S)
            except requests.RequestException as exc:
                if attempt == HEVY_MAX_RETRIES - 1:
                    raise HevyApiError(f"Network error: {exc}") from exc
                time.sleep(HEVY_RETRY_BACKOFF_S * (attempt + 1))
                continue

            if response.status_code == 401:
                raise HevyAuthError("Invalid Hevy API key")

            if response.status_code >= 500:
                if attempt == HEVY_MAX_RETRIES - 1:
                    raise HevyApiError(f"Hevy server error: {response.status_code}")
                time.sleep(HEVY_RETRY_BACKOFF_S * (attempt + 1))
                continue

            if not response.ok:
                raise HevyApiError(f"Hevy API error {response.status_code}: {response.text[:200]}")

            try:
                return response.json()
            except ValueError as exc:
                raise HevyApiError("Hevy returned non-JSON response") from exc

        raise HevyApiError("Max retries exceeded")
