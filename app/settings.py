from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    slack_app_socket_token: SecretStr
    slack_app_bot_token: SecretStr
    slack_channel_id: str


config = Settings()  # ty:ignore[missing-argument]
