from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    secret_key: str
    # Base URL that phones use to open room pages; also the DingTalk login callback host.
    public_base_url: str

    s3_endpoint: str
    s3_access_key: str
    s3_secret_key: str
    s3_bucket: str = "recorder"
    s3_secure: bool = False

    admin_username: str = "admin"
    admin_password: str

    # Uploads accepted at once per API process; extra ones get 503 so devices back off.
    max_concurrent_uploads: int = 20
    # Whether this process claims meetings for transcoding, transcription polling, DingTalk notifications and recording cleanup.
    task_pull_enabled: bool = True
    transcode_concurrency: int = 2
    wav_retention_days: int = 30
    # Shows debug tools on phone pages, such as signing out; never enable in production.
    debug: bool = False

    poco_base_url: str
    poco_web_url: str
    poco_api_key: str

    dingtalk_client_id: str
    dingtalk_client_secret: str
    dingtalk_corp_id: str
    # AgentId of the same internal app, used to send work notifications.
    dingtalk_agent_id: int


settings = Settings()
