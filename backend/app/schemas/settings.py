from pydantic import BaseModel, ConfigDict


class SettingsBase(BaseModel):
    key: str
    value: str
    description: str | None = None


class SettingsCreate(SettingsBase):
    pass


class SettingsUpdate(BaseModel):
    value: str
    description: str | None = None


class Settings(SettingsBase):
    model_config = ConfigDict(from_attributes=True)

