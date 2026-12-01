"""Plant roles and who owns which lifecycle step.

The Machinery Maintenance Manager can always move a machine. Other roles
own the steps that are theirs in the plant: Procurement starts procurement,
Stores receives the delivery, the Production Head accepts the machine into
production, Finance closes the asset by disposing of it.
"""

from odoo import SUPERUSER_ID

MMS_MANAGER_GROUP = "it_maintenance.group_it_maintenance_manager"
MMS_TECHNICIAN_GROUP = "it_maintenance.group_it_maintenance_technician"
MMS_USER_GROUP = "it_maintenance.group_mms_user"

# Functional roles, most specific first. The first match labels the user
# on the activity timeline.
MMS_ROLE_GROUPS = (
    ("it_maintenance.group_mms_director", "Managing Director"),
    ("it_maintenance.group_mms_plant_head", "Plant Head"),
    ("it_maintenance.group_mms_finance", "Finance Controller"),
    ("it_maintenance.group_mms_prod_head", "Production Head"),
    ("it_maintenance.group_mms_prod_supervisor", "Production Supervisor"),
    ("it_maintenance.group_mms_procurement", "Procurement Officer"),
    ("it_maintenance.group_mms_stores", "Stores Keeper"),
    ("it_maintenance.group_mms_quality", "Quality Inspector"),
    ("it_maintenance.group_mms_ehs", "Safety Officer (EHS)"),
    ("it_maintenance.group_mms_operator", "Machine Operator"),
)

# Target stage -> roles (besides the Manager) allowed to move a machine
# into it. Stages not listed are Manager-only. Automatic moves (Under
# Maintenance and back) run as the system and are not restricted.
MMS_STAGE_OWNER_ROLES = {
    "procurement": ("it_maintenance.group_mms_procurement",),
    "planned": ("it_maintenance.group_mms_procurement",),  # PO cancelled
    "received": ("it_maintenance.group_mms_stores",),
    "operational": ("it_maintenance.group_mms_prod_head",),  # handover accepted
    "standby": ("it_maintenance.group_mms_prod_head",),
    "disposed": ("it_maintenance.group_mms_finance",),
}


def _usable(user):
    return user.active and not user.share and user.id != SUPERUSER_ID


def mms_group_users(env, groups):
    """People who hold ``groups`` themselves, for hand-offs.

    Direct members first: a Manager inherits the Technician group, but a
    technician's task should go to the technicians. Users who only inherit
    the group are used when nobody holds it directly.
    """
    groups = groups.sudo()
    direct = groups.user_ids.filtered(_usable)
    return (direct or groups.all_user_ids.filtered(_usable)).with_env(env)


def mms_user_in(env, groups):
    """Is the current user in one of ``groups`` (or the superuser)?"""
    return env.su or bool(env.user.all_group_ids & groups)


def mms_role_label(env, user):
    """Plant role of ``user`` as shown on the timeline."""
    if not user or user.id == SUPERUSER_ID:
        return env._("System")
    user = user.with_env(env)
    if user.share:
        return env._("External")
    for xmlid, label in MMS_ROLE_GROUPS:
        if user.has_group(xmlid):
            return env._(label)  # noqa: INT001 - labels are listed above
    if user.has_group(MMS_MANAGER_GROUP):
        return env._("Maintenance Manager")
    if user.has_group(MMS_TECHNICIAN_GROUP):
        return env._("Maintenance Technician")
    return env._("Machinery User")


def mms_stage_owner_labels(env, stage):
    """Human-readable owners of a stage move, Manager included."""
    labels = [env._("Maintenance Manager")]
    names = dict(MMS_ROLE_GROUPS)
    labels += [env._(names[xmlid]) for xmlid in MMS_STAGE_OWNER_ROLES.get(stage, ())]  # noqa: INT001
    return labels


def mms_user_can_enter_stage(env, stage):
    """May the current user move a machine into ``stage`` by hand?"""
    if env.su or env.user.has_group(MMS_MANAGER_GROUP):
        return True
    return any(env.user.has_group(xmlid) for xmlid in MMS_STAGE_OWNER_ROLES.get(stage, ()))


def mms_stage_owner_users(env, stage):
    """Active internal users holding a role that owns ``stage``."""
    users = env["res.users"]
    for xmlid in MMS_STAGE_OWNER_ROLES.get(stage, ()):
        group = env.ref(xmlid, raise_if_not_found=False)
        if group:
            users |= mms_group_users(env, group)
    return users
