# SPDX-FileCopyrightText: 2026 Inria
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Experiment data directory in the home of the users.

The users own their home: any name in it can be a link of the user, to
anywhere the site manager can write (the homes of the other users, its own
data). The directories and files are opened from the home with O_NOFOLLOW,
one component at a time; the only link followed is ~/.iot-lab to .senslab.
"""

import os
import stat

# Name of the directory in every path written: the users and the docs know
# ~/.iot-lab/<exp id>. It is a link to the real directory, ~/.senslab (from
# SensLAB, the former name of the testbed), made by the home_users_sync cron
# of iot-lab-install.
USER_DATA_DIR = ".iot-lab"
USER_DATA_REAL_DIR = ".senslab"

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def user_exp_path(users_home: str, user_login: str, exp_id: int) -> str:
    """~/.iot-lab/<exp id> of a user"""
    return os.path.join(users_home, user_login, USER_DATA_DIR, str(exp_id))


def user_exp_log_path(users_home: str, user_login: str, exp_id: int, name: str) -> str:
    """~/.iot-lab/<exp id>/log/<name>, for the messages"""
    return os.path.join(user_exp_path(users_home, user_login, exp_id), "log", name)


def check_name(name: str) -> str:
    """A single path component, from the users or the experiments"""
    if not name or name in (".", "..") or "/" in name or "\0" in name:
        raise ValueError(f"invalid name: {name!r}")
    return name


def open_dir(parent_fd: int, name: str, create: bool = False) -> int:
    """Open a sub-directory, not a link. With create, a missing one is
    created (mode 770) and a link in its place replaced by it.

    Returns a file descriptor, closed by the caller.
    """
    check_name(name)
    if create:
        try:
            if stat.S_ISLNK(os.lstat(name, dir_fd=parent_fd).st_mode):
                os.unlink(name, dir_fd=parent_fd)
                os.mkdir(name, 0o770, dir_fd=parent_fd)
        except FileNotFoundError:
            try:
                os.mkdir(name, 0o770, dir_fd=parent_fd)
            except FileExistsError:
                pass
    return os.open(name, _DIR_FLAGS, dir_fd=parent_fd)


def open_user_data_dir(users_home: str, user_login: str, create: bool = False) -> int:
    """~/.iot-lab of a user: the real directory .senslab through the
    .iot-lab link, or .iot-lab when it is a real directory.

    With create (start of an experiment, a home the cron hasn't set up
    yet): the real directory and the link are made as home_users_sync does,
    a .iot-lab pointing elsewhere is replaced. Without, it is refused
    (ValueError).
    """
    home_fd = os.open(os.path.join(users_home, check_name(user_login)), _DIR_FLAGS)
    try:
        try:
            mode = os.lstat(USER_DATA_DIR, dir_fd=home_fd).st_mode
        except FileNotFoundError:
            mode = None
        if mode is not None and stat.S_ISDIR(mode):
            return os.open(USER_DATA_DIR, _DIR_FLAGS, dir_fd=home_fd)
        if (
            mode is not None
            and stat.S_ISLNK(mode)
            and os.readlink(USER_DATA_DIR, dir_fd=home_fd) == USER_DATA_REAL_DIR
        ):
            return open_dir(home_fd, USER_DATA_REAL_DIR, create)
        if not create:
            raise ValueError(
                f"{user_login}: {USER_DATA_DIR} is not a link to {USER_DATA_REAL_DIR}"
            )
        if mode is not None:
            os.unlink(USER_DATA_DIR, dir_fd=home_fd)
        data_fd = open_dir(home_fd, USER_DATA_REAL_DIR, create=True)
        os.symlink(USER_DATA_REAL_DIR, USER_DATA_DIR, dir_fd=home_fd)
        return data_fd
    finally:
        os.close(home_fd)


def open_user_exp_subdir(
    users_home: str, user_login: str, exp_id: int, name: str
) -> int:
    """~/.iot-lab/<exp id>/<name> (a directory of the experiment, created by
    the site manager at the start), not created here"""
    fd = open_user_data_dir(users_home, user_login)
    for component in (str(exp_id), name):
        try:
            next_fd = open_dir(fd, component)
        finally:
            os.close(fd)
        fd = next_fd
    return fd
