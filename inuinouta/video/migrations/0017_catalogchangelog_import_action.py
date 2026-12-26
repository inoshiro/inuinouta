from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('video', '0016_catalogchangelog'),
    ]

    operations = [
        migrations.AlterField(
            model_name='catalogchangelog',
            name='action',
            field=models.CharField(choices=[('create', '作成'), ('update', '更新'), ('import', '一括登録')], max_length=16, verbose_name='操作'),
        ),
    ]
