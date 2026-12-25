from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_free_key: str = ""
    gemini_paid_key: str = ""

    groq_api_key: str = ""
    openrouter_api_key: str = ""

    railradar_key: str = ""

    telegram_token: str = ""
    telegram_testers: str = ""  # Telegram IDs, separated by commas

    whatsapp_app_secret: str = ""
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""

    # For one person. Groq's free plan allows 10 a minute and 100 a day for everyone together
    questions_a_minute: int = 10
    questions_a_day: int = 100

    auto_update: bool = True  # look for new timetables by itself, about once a day

    otp_url: str = "http://localhost:8080/otp/gtfs/v1"

    @property
    def telegram_tester_ids(self) -> set[int]:
        return {int(part) for part in self.telegram_testers.split(",") if part.strip()}


settings = Settings()
