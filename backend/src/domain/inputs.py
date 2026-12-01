from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator


Code = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9-]{0,19}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Attempt(Strict):
    bit: Code
    depth_um: int | None = Field(ge=0, le=50_000)


class Glyph(Strict):
    glyph: Code
    attempts: list[Attempt] = Field(max_length=12)


class Lintel(Strict):
    lintel: Code
    glyphs: list[Glyph] = Field(max_length=30)


class Payload(Strict):
    lintels: list[Lintel] = Field(min_length=1, max_length=45)
    min_depth_um: int = Field(ge=0, le=50_000)

    @model_validator(mode="after")
    def unique_jobs(self):
        if len({item.lintel for item in self.lintels}) != len(self.lintels):
            raise ValueError("门楣编号必须唯一")
        return self
