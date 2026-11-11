from core.test_helpers import LogInHelper

def second_admin(username):
    from core.models import Role
    admin_role = Role.objects.filter(is_system=64, validity_to__isnull=True).values_list('id', flat=True).first()
    return LogInHelper().get_or_create_user_api(username=username, roles=[admin_role])
