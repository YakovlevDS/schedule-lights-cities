# Світло → Android-додаток для F-Droid + сповіщення (пошагово)

Нічого з цього я не міг зібрати в своєму середовищі (немає Android SDK), тому APK не перевірений.
Логіку сповіщень (native-notify.js) я прогнав у Node на вашому реальному schedule.json: нагадування рахуються правильно.

## 0. Что в этом наборе
- package.json, capacitor.config.json — обгортка Capacitor
- scripts/build-www.sh — збирає www/ з файлів PWA
- native-notify.js — локальні сповіщення (без Firebase)
- scripts/notify_ntfy.py + fdroid/workflow-patch.yml — серверні пуші через ntfy
- fastlane/metadata/android/uk/* — опис для F-Droid
- fdroid/io.github.yakovlevds.schedulelights.yml — файл для fdroiddata

## 1. Підготовка репозиторію
1. Скопіюйте весь набір у корінь репо schedule-lights-cities (зберігаючи папки).
2. Додайте файл LICENSE (наприклад GPL-3.0 або MIT). Без вільної ліцензії F-Droid не візьме.
3. У index.html першим рядком у <head> додайте:
   `<script src="native-notify.js"></script>`
4. У sw.js в масив SHELL додайте 'native-notify.js'.
5. Додайте в .gitignore: node_modules/ та www/ (папка android/ має БУТИ в git, крім android/app/build).

## 2. Створення Android-проєкту (локально, потрібні Node 18+, JDK 17, Android Studio)
1. `npm install`
2. `npm run build:www`
3. `npx cap add android`
4. `npx cap sync android`
5. Відкрийте android/app/src/main/AndroidManifest.xml і додайте перед <application>:
   `<uses-permission android:name="android.permission.SCHEDULE_EXACT_ALARM"/>`
6. У android/app/build.gradle перевірте versionCode 1 і versionName "1.0.0".
7. Іконка: Android Studio → правий клік на res → New → Image Asset, візьміть icon-512.png.
8. Перевірка: `npx cap run android` (телефон або емулятор). Увімкніть кнопку 🔔, оберіть чергу,
   перевірте, що сповіщення приходить (для тесту тимчасово поставте LEAD_MIN = 1 у native-notify.js).
9. Закомітьте все, включно з package-lock.json і папкою android/.

## 3. Публікація в F-Droid
1. На GitHub створіть тег і реліз: `git tag v1.0.0 && git push origin v1.0.0`.
2. Зробіть fork https://gitlab.com/fdroid/fdroiddata (потрібен акаунт GitLab).
3. Скопіюйте fdroid/io.github.yakovlevds.schedulelights.yml у metadata/ вашого форка.
4. (Необов'язково) локальна перевірка за інструкцією fdroiddata/CONTRIBUTING.md: `fdroid lint`, `fdroid build`.
5. Створіть Merge Request. CI перевірить збірку; рев'юери можуть попросити правки (це нормально).
6. Після злиття додаток з'явиться в каталозі F-Droid через кілька днів. Нові версії підхоплюються
   автоматично з тегів (UpdateCheckMode: Tags), тож для оновлення: підняти versionCode/versionName + новий тег.

Типові причини відмови: немає LICENSE; у збірці є залежності Google; збірка не відтворюється без
package-lock.json; скрипти завантажуються з CDN. У вашому index.html зовнішніх скриптів я не бачив.

## 4. Сповіщення, варіант А: локальні (вже в наборі)
Працюють у самому додатку без сервера: native-notify.js читає кеш графіка з localStorage,
для вибраної черги планує сповіщення за 15 хв до кожної зміни на сьогодні й завтра,
і перепланує при зміні даних/черги. Після перезавантаження телефону плагін відновлює сповіщення.
Обмеження: графік на завтра з'являється, лише коли ви відкрили додаток після його публікації.

## 5. Сповіщення, варіант Б: серверні пуші через ntfy (щоб приходило й коли додаток закритий)
1. Встановіть на телефон додаток ntfy (є в F-Droid).
2. У ntfy натисніть «+» і підпишіться на топік, наприклад `yakovlevds-svitlo-zaporizhzhia-1-1`
   (формат: yakovlevds-svitlo-<місто>-<черга через дефіс>).
3. У .github/workflows/deploy.yml додайте два кроки з fdroid/workflow-patch.yml.
4. Скрипт щогодини порівнює новий графік з опублікованим на Pages і шле повідомлення в топіки змінених черг.
5. Важливо: топіки на ntfy.sh публічні — будь-хто, хто знає назву, може підписатися або написати.
   Для закритого варіанту підніміть власний ntfy-сервер (NTFY_SERVER у workflow).
6. Опційно: додайте в index.html кнопку-посилання `ntfy://subscribe/ntfy.sh/<топік>`,
   щоб підписка була в один дотик.
