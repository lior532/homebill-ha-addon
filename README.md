# HomeBill

הוצאות משותפות, חשבון ברור — אפליקציה מקומית ל־Home Assistant OS.

HomeBill מנהלת כמה קבוצות הוצאות, טבלה אישית לכל משלם והתחשבנות נפרדת לכל חודש. הקוד מופץ דרך GitHub; הוצאות, שמות משתמשים, קבוצות ויתרות נשמרים בשרת Home Assistant בלבד.

## התקנה דרך GitHub

לאחר שהמאגר הזה זמין בכתובת שלהלן:

[![הוספת מאגר HomeBill](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Flior532%2Fhomebill-ha-addon)

1. ב־Home Assistant OS פתחו **הגדרות → אפליקציות / תוספים → החנות → ⋮ → מאגרים**.
2. הוסיפו `https://github.com/lior532/homebill-ha-addon`.
3. בחרו HomeBill והתקינו. ההתקנה הראשונה בונה את האפליקציה על השרת ועשויה לקחת מספר דקות.
4. הפעילו ובחרו **Open Web UI / פתיחת ממשק**. אפשר להפעיל הצגה בסרגל הצד.
5. כל משתמש עם חשבון Home Assistant שרוצה להשתתף יפתח את HomeBill פעם אחת. לאחר מכן הוא יופיע ברשימת המשתמשים. לחצו רענון אם הרשימה פתוחה כבר.
6. צרו קבוצה חדשה ובחרו את המשתתפים. היוצר מוגדר אוטומטית כמנהל.

אין צורך ב־Samba, ב־HACS, בהעתקת תיקיות, באסימון API או בפתיחת פורט לרשת. אין כאן שינוי ב־WorkTracker.

## פרופילים בגרסה 0.2.0

״הגדרות פרופילים״ מאפשרות ליצור כינוי ולקשר ישות Person לחשבון המשויך לה ב־Home Assistant, או ליצור פרופיל אורח ללא חשבון. קבוצות מנוהלות בנפרד. תוסף HomeBill מבקש כעת גישה ל־Home Assistant Core API, שמעניקה לתוסף הרשאות מנהל ל־Core, כדי לקרוא את ישויות Person. מומלץ לגבות לפני העדכון.

## תכונות הבסיס

- מספר קבוצות, פרטיות לפי קבוצה ומנהל אוטומטי עם כיתוב ״מנהל/ת״.
- הוספה והסרה של משתתפים מתוך הגדרות הקבוצה.
- משתתפים מקושרים לחשבונות Home Assistant, או משתתפים ללא חשבון לצורכי התחשבנות בלבד.
- טבלה אישית לפי המשלם, ויצירה/עריכה בשם חבר אחר בקבוצה.
- חישוב באגורות, חלוקה שווה ושמירת הרכב החלוקה המקורי של כל הוצאה.
- התחשבנות חודשית והצעה להעברות, כולל החזר חלקי והחזר בחודש מאוחר יותר.
- סגירת חודש ופתיחה מחדש על ידי מנהל בלבד.
- זיהוי משתמש דרך Ingress ובדיקות הרשאה בצד השרת.
- יומן שינויים, בדיקת נתונים שהתיישנו ומניעת כפילויות בניסיון חוזר.
- עברית, RTL, תצוגת נייד ובורר תאריכים שמדגיש את היום.

גרסה ראשונית לשימוש ניסיוני. מחיקת הוצאות/קבוצות, ביטול החזרים, העברת ניהול, קישור משתתף ללא חשבון לחשבון קיים, חלוקה לא שווה ותשלומים בפועל אינם כלולים. בדקו את ההתקנה והגיבוי לפני שימוש כמאגר ההוצאות היחיד שלכם.

## עדכונים

שינויים עולים ל־GitHub עם העלאת `version` ב־`homebill/config.yaml`. בצעו בדיקת עדכונים בחנות ובחרו עדכון ב־HomeBill. הנתונים ב־`/data/homebill.db` נשמרים בעדכון רגיל. אין להסיר ולהתקין מחדש לצורך עדכון. לפני שינוי גרסה בצעו גיבוי של HomeBill דרך Home Assistant.

[הוראות שימוש, הרשאות ופתרון תקלות](homebill/DOCS.md)

## פיתוח ובדיקות

Python 3.13, SQLite וממשק JavaScript ללא תהליך build או תלות ב־CDN.

```sh
cd homebill
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
node --check static/app.js
```

GitHub Actions מפעיל בדיקות ובניית Docker. ההפצה אינה דורשת פרסום image: ה־Supervisor בונה מתוך הקוד במאגר.

לפיתוח מקומי בלבד, הגדירו `HOMEBILL_DEV_USER` למזהה בדיקה בן 32 תווי hex, ו־`HOMEBILL_DB` לקובץ מקומי. הפעילו `python -m backend.server`. מצב זה מאזין ל־127.0.0.1 בלבד ואינו זמין כאשר קיים `SUPERVISOR_TOKEN`. אין להפעיל אותו בהתקנת Home Assistant. אין בורר משתמשים בגרסת הייצור.

## מקורות טכניים

- [Home Assistant Ingress: אימות, כותרות זהות והגבלת הגישה ל־Supervisor](https://contributors.home-assistant.io/apps/guides/ingress/)
- [מבנה מאגר והוספתו לחנות](https://contributors.home-assistant.io/apps/guides/repository/)
- [אפשרויות האפליקציה, אחסון וגיבויים](https://contributors.home-assistant.io/apps/reference/configuration/)
