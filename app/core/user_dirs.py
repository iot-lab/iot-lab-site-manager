"""Experiment data directory in the home of the users."""

import os

# Name of the directory in every path written: the users and the docs know
# ~/.iot-lab/<exp id>. It is a link to the real directory, ~/.senslab (from
# SensLAB, the former name of the testbed), made by the home_users_sync cron
# of iot-lab-install.
USER_DATA_DIR = ".iot-lab"
USER_DATA_REAL_DIR = ".senslab"


def user_exp_path(users_home: str, user_login: str, exp_id: int) -> str:
    """~/.iot-lab/<exp id> of a user"""
    return os.path.join(users_home, user_login, USER_DATA_DIR, str(exp_id))


def user_exp_log_path(users_home: str, user_login: str, exp_id: int, name: str) -> str:
    """File of the log directory of an experiment, ~/.iot-lab/<exp id>/log/<name>"""
    return os.path.join(user_exp_path(users_home, user_login, exp_id), "log", name)
