# Shelf Life — first version

## Agreed requirements

One person, local computer, local storage, primarily desktop.
Start empty and enter everything manually.

Track books, comics, films, TV, music, video games, and tabletop games.
Other purchases/activities and social features are deferred.

The priorities are:
1. Quickly record a haul, including photos and details.
2. See what is owned and avoid accidental duplicate purchases.
3. Record sessions, progress, completions, and written reactions.

Home prioritizes recent hauls, with an occasional random owned backlog item.
Ownership and progress are separate; completing something keeps it in the collection.

## Data

Haul: name, acquisition date, notes, photos; contains multiple collection items.

Item: title, creator, media type, condition, notes/overall reaction, photos,
optional acquisition date, optional haul link, and current status.

Session: item, date, notes, amount covered with a unit, stopping point, minutes.
Optional fields can be left blank. Sessions are editable and backdatable.

Statuses: not started, in progress, finished, abandoned.
Only the first two belong to the backlog. All entries represent owned items.
No numeric ratings, prices, stores, edition fields, format fields, or imports.

## Practical defaults to revisit after use

- “Shelf Life” is a working name.
- The random pick refreshes on launch or with “Another pick”; normal navigation keeps it.
- Duplicate matches warn; explicit confirmation permits multiple copies.
- Session order uses session date, not entry date.
- The first logged session changes not started to in progress; other statuses are manual.
- Overall reaction and other personal notes share an editable text field.
- Deleting a haul preserves its items; deleting an item also deletes its sessions.
- Date and optional image fields are kept simple; custom fields are deferred.

## Screens

Home: recent haul lists, one backlog suggestion, recent sessions.
Collection: searchable and filterable catalog.
Backlog: owned unfinished items.
Activity: dated session diary across all items.
Haul: its items, notes, photos, and editing.
Item: notes, condition, status, photos, current stopping point, and session history.
Modal forms: add/edit haul, add/edit item, add/edit session.

## Visual direction

True white canvas, pine sidebar, chartreuse action color, pale sage backlog panel.
Georgia serif for collection headings, system sans for forms and navigation.
Open haul rows separated by rules; no analytics dashboard or rating interface.
The generated concept uses demonstration content only; the application starts empty.
The executable UI uses the same layout, palette, and type hierarchy. Body and control
text use readable desktop sizes instead of the oversized concept lettering.

## Implementation

Python HTTP server + Psycopg 3 + PostgreSQL 18 + browser-native JavaScript modules.
App and database run locally in Docker Compose; Postico connects on localhost port 5438.
PostgreSQL transactions and an advisory lock make haul creation and duplicate checks atomic.
Native UUID, date, and timestamp columns are used in the database; the existing JSON API is retained.
Uploaded images remain in data/photos. An export ZIP contains a PostgreSQL snapshot dump and referenced images.
An idempotent importer preserves the original SQLite collection as a rollback source.
No remote hosting is required.
