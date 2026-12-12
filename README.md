# Сборка Minecraft-проектов в GitHub Actions

1. Проект кладётся в `projects/<имя>/`.
2. Actions соберёт изменённые проекты; готовый файл — внизу страницы запуска, в Artifacts.
3. Проверка самой сборки: Actions → Build Minecraft Project → Run workflow → галочка selftest.

`gemini/` — инструкция и база знаний для проекта в Gemini.
Новая версия Minecraft добавляется в `templates/versions.json`.
