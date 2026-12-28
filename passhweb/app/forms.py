from flask_wtf import FlaskForm
from wtforms import StringField, BooleanField, SelectField, IntegerField
from wtforms.validators import DataRequired, NumberRange, Optional
from wtforms.widgets import PasswordInput, TextArea
import config

class LoginForm(FlaskForm):
    email = StringField('email', validators=[DataRequired()])
    password = StringField('password', validators=[DataRequired()])
    remember_me = BooleanField('remember_me', default=False)
    

class CodeForm(FlaskForm):
    code = StringField('code', validators=[DataRequired()])


class PasswordForm(FlaskForm):
    old = StringField('old', widget=PasswordInput())
    password = StringField('password', widget=PasswordInput(),
                           validators=[DataRequired()])
    again = StringField('again', widget=PasswordInput(),
                        validators=[DataRequired()])


class TargetForm(FlaskForm):
    name = StringField('name', validators=[DataRequired()])
    if config.DBP:
        choices = [('ssh', 'SSH'),
                   ('mysql', 'MySQL'),
                   ('oracle', 'Oracle'),
                   ('postgresql', 'PostgreSQL')]
    else:
        choices = [('ssh', 'SSH')]
    targettype = SelectField('targettype', choices = choices,
                             default = ("ssh", "SSH"))
    hostname = StringField('hostname', validators=[DataRequired()])
    login = StringField('login', validators=[])
    port = IntegerField('port', validators=[NumberRange(min=0, max=7200)])
    sessiondur = IntegerField('sesssiondur', validators=[NumberRange(min=0, max=7200)])
    sshoptions = StringField('sshoptions', validators=[])
    comment = StringField('comment', validators=[])
    changepwd = BooleanField('changepwd', default=False)
    changekey = BooleanField('changekey', default=True)
    

MFA_CHOICES = [("", "MFA: default of passhportd.ini"),
               ("none", "MFA: none"),
               ("choice", "MFA: user's choice (TOTP or security key)"),
               ("totp", "MFA: TOTP (code on a phone)"),
               ("fido2", "MFA: security key (FIDO2)")]


# Users without SSH key
WEB_MFA_CHOICES = [("choice", "Phone or security key: they choose"),
                   ("totp", "Phone only (TOTP)"),
                   ("fido2", "Security key only (FIDO2)")]


class UserForm(FlaskForm):
    name = StringField('name', validators=[DataRequired()])
    sshkey = StringField('sshkey', widget=TextArea(), 
                         validators=[DataRequired()])
    comment = StringField('comment', validators=[])
    logfilesize = IntegerField('logfilesize', validators=[NumberRange(min=0, max=65535), Optional()])
    # Second factor at SSH login, changed by superadmins only
    mfa_method = SelectField('mfa_method', choices=MFA_CHOICES, default="",
                             validators=[Optional()])
    # Local account: password in PaSSHport
    local = BooleanField('local', default=False)
    ends = StringField('ends', validators=[])
    login_hours = StringField('login_hours', validators=[])


class UsergroupForm(FlaskForm):
    name = StringField('name', validators=[DataRequired()])
    comment = StringField('comment', validators=[])


class TargetgroupForm(FlaskForm):
    name = StringField('name', validators=[DataRequired()])
    comment = StringField('comment', validators=[])
