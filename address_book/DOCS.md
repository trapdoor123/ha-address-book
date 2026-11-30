# Address Book

A private address book for friends and family that lives in Home Assistant. Use it to:

- keep addresses up to date (with history and undo)
- run the Christmas card list
- see upcoming birthdays
- print address labels on Avery J8163 sheets

Open it from the **Address Book** item in the sidebar. It works the same in the Home Assistant mobile app, and over Tailscale.

## First run

1. **Import your address list.** Go to More → Import → Address list, and upload the Excel file.
   - Check the column matching. Columns like `Sent 2019` and `Rcvd 2021` become each year's Christmas history.
   - Look over the preview. You can fix envelope names and family members there. In the family list, write `(d)` after someone who has passed away and `(dog)` after a pet.
   - Rows that are **hidden in Excel** (for example by a filter) are shown separately. They're imported as **archived**, on the assumption they're not needed, unless you untick "Archive it".
   - Confirm. Households that need a second look are tagged **Check import**.
2. **Review the hidden rows.** The home page links to a quick review. Choose **Keep**, **Archive** or **Delete** for each one, or **Archive all the rest**.
3. **Work through "To check".** The home page links to the flagged households. Fix each one, then tap **✓ Looks fine**.
4. **Import birthdays.** Go to More → Import → Birthdays, and upload the birthdays CSV.
   - Confident matches are pre-selected. Best guesses are highlighted.
   - Choose "New person in a household…" for anyone who isn't in the address book yet.
5. **Calibrate the labels.** Go to Settings → Labels → Print a test sheet.
   - Print it on plain A4 at **Actual size / 100%**, then hold it against a J8163 sheet.
   - If the text isn't centred, nudge the offsets and test again.

Everything you do is recorded in **History** with your Home Assistant name, and any change can be undone. Each import counts as a single change, so you can undo all of it and import again.

## Christmas

On the Christmas page, choose **Start Christmas 2026**. This copies everyone on the card list into this year's checklist.

- Tick **written**, **posted/given** and **got one** as you go.
- **Print labels** makes a sheet for every posted card that doesn't have a label yet.
- The deadline banner shows the last posting dates and how many cards still need to go.
- **Review** (after Christmas) lists who you sent to but didn't hear from, and who sent you a card you didn't send back.

Last posting dates are read from Royal Mail's website. From 1 September the add-on checks once a week until this year's dates appear (usually in October), then stops until next year. You can see the dates, change them, or check again straight away in Settings. A date you enter yourself is never overwritten.

## Labels

You can print labels from several places:

- a household page
- a birthday
- the Christmas page
- More → Print labels, which lets you pick several households

When you print, you can change the name on any label just for that print, and choose which position on the sheet to start from. The app remembers where the last sheet finished, so a part-used sheet gets used up.

Opening the PDF in the Home Assistant phone app hands it to your phone's PDF viewer. For label sheets, printing from a computer is usually the easiest.

## Notifications

In Settings → Notifications, enter your phone's notify service, e.g. `mobile_app_your_phone`. To find it, go to Developer tools → Actions and search for "notify". The add-on uses it to tell you when this year's Royal Mail posting dates are published. Birthday reminders and Todoist tasks come in the next version.

## Your data

- Data is stored in the add-on's own folder, and Home Assistant backups include it.
- Settings → Your data has Excel and CSV exports, plus a full JSON backup.
- You can restore from a JSON backup on the same page.
- Deleted households and people go to the **Bin** first.
