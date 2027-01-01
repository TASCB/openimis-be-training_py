import json

from django.db import migrations

MENU_ID = 'TrainingMainMenu'
ENTRY_ID = 'training.setup'


def with_setup_entry(config):
    menus = []
    for menu in config.get('menus') or []:
        submenus = menu.get('submenus') or []
        if menu.get('id') == MENU_ID and all(entry.get('id') != ENTRY_ID for entry in submenus):
            last = max((entry.get('position') or 0 for entry in submenus), default=0)
            menu = {**menu, 'submenus': [*submenus, {'position': last + 1, 'id': ENTRY_ID}]}
        menus.append(menu)
    return {**config, 'menus': menus} if menus else config


def forwards(apps, schema_editor):
    ModuleConfiguration = apps.get_model('core', 'ModuleConfiguration')
    for row in ModuleConfiguration.objects.filter(module='fe-core', layer='fe'):
        config = json.loads(row.config or '{}')
        updated = with_setup_entry(config)
        if updated != config:
            ModuleConfiguration.objects.filter(pk=row.pk).update(config=json.dumps(updated))


class Migration(migrations.Migration):

    dependencies = [
        ('training', '0014_topics_and_question_sets'),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
