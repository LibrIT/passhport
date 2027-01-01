# -*-coding:Utf-8 -*-

from app import app, db
from app.models_mod import exttargetaccess
from datetime import datetime

from .. import utilities as utils


def listexttargetaccess(username):
    """List current open access for current user"""
    now = datetime.now()

    query  = db.session.query(exttargetaccess.Exttargetaccess) \
             .filter(exttargetaccess.Exttargetaccess.stopdate > str(now)).all()

    result = [taccess for taccess in query 
            if taccess.show_username() == username and taccess.proxy_pid != 0 ]
        
    return result


@app.route("/internal/target/openedaccess/<name>")
def api_opened_access(name):
    """Return a json formatted target and connection infos for this user"""
    openaccess = listexttargetaccess(name)
    output = '{}'
    doneelt = []
    if openaccess:
        output = '{\n'
        for elt in openaccess:
            if not elt.show_targetname() in doneelt:
                doneelt.append(elt.show_targetname())
                output = output + '"' + elt.show_targetname() + '" : {\n'
                output = output + '"proxy_ip" : "' + elt.proxy_ip  + '",\n'
                output = output + '"proxy_port" : "' + str(elt.proxy_port) + '",\n'
                enddate = format(datetime.strptime(
                         elt.stopdate, "%Y-%m-%d %H:%M:%S.%f"), '%H:%M')
                output = output + '"enddate" : "' + enddate + '"},\n'
        output = output[:-2] + '\n}\n'

    return utils.response(output, 200)
