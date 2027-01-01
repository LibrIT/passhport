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
    choices = [('ssh', 'SSH')]
    if config.RDP:
        choices.append(('rdp', 'Remote desktop (Windows)'))
    if config.DBP:
        choices += [('mysql', 'MySQL'),
                    ('oracle', 'Oracle'),
                    ('postgresql', 'PostgreSQL')]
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
    # Windows account. Never written in the page
    secret = StringField('secret', widget=PasswordInput())
    

MFA_CHOICES = [("", "Default of passhportd.ini"),
               ("none", "none"),
               ("choice", "choice: phone or security key, the user picks"),
               ("totp", "totp: code of a phone"),
               ("fido2", "fido2: security key only")]
WEB_MFA_CHOICES = MFA_CHOICES[2:] # users without SSH key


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
    # Logs in with a password, although there is a SSO
    no_sso = BooleanField('no_sso', default=False)
    ends = StringField('ends', validators=[])
    login_hours = StringField('login_hours', validators=[])


class UsergroupForm(FlaskForm):
    name = StringField('name', validators=[DataRequired()])
    comment = StringField('comment', validators=[])


class TargetgroupForm(FlaskForm):
    name = StringField('name', validators=[DataRequired()])
    comment = StringField('comment', validators=[])
