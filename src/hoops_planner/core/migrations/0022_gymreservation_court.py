from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0021_task_multiplier'),
    ]

    operations = [
        migrations.AddField(
            model_name='gymreservation',
            name='court',
            field=models.CharField(
                blank=True,
                choices=[('', 'Whole gym'), ('1', 'Court 1'), ('2', 'Court 2')],
                default='',
                help_text='Which part of the gym is reserved. Blank = whole gym (all courts).',
                max_length=1,
            ),
        ),
    ]
