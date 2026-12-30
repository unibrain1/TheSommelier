# Menu plan

How to get your meal plan from Google Calendar into The Sommelier, and how to write entries that pair well.

[Back to the README](../README.md)

The sync reads your meal plan from a Google Calendar through its secret `.ics` URL. It finds food words in each event and uses them to suggest a wine. [Architecture](architecture.md#food-wine-pairing) explains the results.

The calendar is optional. [Menu pairing](features.md#menu-pairing) tells what happens without it.

## Set up the calendar

You can add meals by hand, or use a recipe manager such as [Paprika](https://www.paprikaapp.com).

### Using Paprika (recommended)

Paprika is a recipe manager that can sync meal plans to Google Calendar.

1. In Paprika, go to **Settings → Calendar → Google Calendar**.
2. Sign in with your Google account. Select or create a calendar, for example "Menu Plan".
3. Plan your meals in the Paprika meal planner. Paprika copies them to the calendar.

### Using any calendar

Add meal events to any Google Calendar. Name each event after the meal, for example "Grilled Lamb Chops".

### Getting the calendar .ics URL

1. Open [Google Calendar](https://calendar.google.com) in a browser.
2. Click the **⋮** menu next to your meal plan calendar, then **Settings and sharing**.
3. Scroll to **Integrate calendar**.
4. Copy the **Secret address in iCal format**. It looks like this:

   ```text
   https://calendar.google.com/calendar/ical/...%40group.calendar.google.com/private-.../basic.ics
   ```

5. Add it to your `.env` as `GOOGLE_CALENDAR_ICS_URL`. Keep it private. With the published image, also remove the `# ` from the `GOOGLE_CALENDAR_ICS_URL` line in `compose.yaml`.

## Write menu entries

| Field | Example |
| --- | --- |
| **Title** | `Grilled Lamb Chops` |
| **Description** (optional) | `Italian style, with risotto` |

The sync reads both the title and the description, so you can be brief. Put the protein, the method and the cuisine in the title, because with Claude on, Claude reads only the title.

- **Lead with the protein**: "Salmon with asparagus" works, "Dinner" doesn't
- **Add cuisine when relevant**: "Thai green curry" triggers different pairings than just "curry"
- **Cooking method helps**: "Braised short ribs" and "Grilled steak" both match on both the protein and the method
- **Several keywords add up**: "Grilled lamb" matches both "grilled" (bold red or rosé) and "lamb" (bold red). Both support the same suggestion.
- **More detail gives better pairings**: A descriptive title gives the sync more to match.

### Recognized food words

These are some examples. The full list is in [`scripts/wine_keywords.py`](../scripts/wine_keywords.py).

- **Proteins**: beef, chicken, salmon
- **Cuisines and cooking methods**: italian, thai, grilled
- **Dishes and styles**: pasta, curry, vegetarian

### Side dishes and desserts

The sync has no special rule for side dishes or desserts. It looks for food words in each entry, so an entry such as "Caesar salad" gets a pairing.
