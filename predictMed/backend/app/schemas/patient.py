from pydantic import BaseModel, ConfigDict, Field


class Patient(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    member_key: str
    gender: int
    age: int
    SBP: float | None = None
    BMI: float | None = None
    Hb: float | None = None
    Alb: float | None = None
    Cr: float
    UPCR: float | None = None
    hypertension: int
    prevalence_of_CVD: int = Field(alias="prevalence of CVD")
    diabetes: int
    use_of_RAASi: int = Field(alias="use of RAASi")
    use_of_CCB: int = Field(alias="use of CCB")
    use_of_diuretics: int = Field(alias="use of diuretics")
    urinary_occult_blood: float | None = Field(default=None, alias="urinary occult blood")


class PatientHistory(BaseModel):
    member_key: str
    visit_month: int
    egfr: float
    equation_evidence: str
