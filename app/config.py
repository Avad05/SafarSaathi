from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_free_key: str = ""
    gemini_paid_key: str = ""

    railradar_key: str = ""

    whatsapp_app_secret: str = ""
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""

    otp_url: str = "http://localhost:8080/otp/gtfs/v1"


settings = Settings()
