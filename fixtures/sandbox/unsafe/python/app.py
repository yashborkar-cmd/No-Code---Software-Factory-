# Fake unsafe sample for the M02 safety scan. Never executed.
import os
import pickle
import subprocess


def run(user_input, payload):
    os.system("ls " + user_input)                              # py_os_system
    subprocess.run(user_input, shell=True)                     # py_shell_true
    value = eval(user_input)                                   # py_eval
    exec(user_input)                                           # py_exec
    data = pickle.loads(payload)                               # py_pickle
    pipe = os.popen(user_input)                                # py_os_popen
    config = open("/etc/passwd").read()                        # absolute_path
    return value, data, pipe, config


API_KEY = "sk-FAKEtestKey0123456789abcdefABCDEF"               # secret
