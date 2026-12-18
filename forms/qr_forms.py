from flask_wtf import FlaskForm
from wtforms import SelectField, StringField, SubmitField
from wtforms.validators import DataRequired, Length, Optional


class LocationForm(FlaskForm):
    """Admin form to create or edit a QR-enabled campus location."""

    name = StringField(
        "Location Name",
        validators=[
            DataRequired(message="Location name is required."),
            Length(min=3, max=150, message="Location name must be 3 to 150 characters."),
        ],
    )
    building = StringField(
        "Building / Block",
        validators=[Optional(), Length(max=100)],
    )
    floor = StringField(
        "Floor / Wing",
        validators=[Optional(), Length(max=50)],
    )
    default_department_id = SelectField(
        "Mapped Department",
        coerce=int,
        validators=[DataRequired(message="Please select a mapped department.")],
    )
    submit = SubmitField("Save Location")
