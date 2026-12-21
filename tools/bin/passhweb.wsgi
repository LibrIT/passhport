import sys
sys.path.insert(0, '/home/passhport/passhport/passhweb')

import config
from app import app as application

# Never a secret written in the sources (session cookies could be forged)
application.config['SECRET_KEY'] = config.SECRET
