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
   - Confirm.
2. **Work through "Needs attention".** The home page links to it. Each household shows what's worth a look, e.g. no postcode. Fix it, or tap **It's fine** if it's expected, such as a household you only deliver to by hand.
3. **Import birthdays.** Go to More → Import → Birthdays, and upload the birthdays CSV.
   - Confident matches are pre-selected. Best guesses are highlighted.
   - Choose "New person in a household…" for anyone who isn't in the address book yet.
4. **Calibrate the labels.** Go to Settings → Labels → Print a test sheet.
   - Print it on plain A4 at **Actual size / 100%**, then hold it against a J8163 sheet.
   - If the text isn't centred, nudge the offsets and test again.

Everything you do is recorded in **History** with your Home Assistant name, and any change can be undone. Each import counts as a single change, so you can undo all of it and import again.

## When someone sets up home

There are two ways to record someone leaving a household. Which one to use depends on where you send their card:

- **They have their own place now, and you write to them there:** open the person and choose **Start their own household**. They move into a new household with their birthday and history, and anyone else who's going with them (a partner, say) can move too. You can add the new address straight away or later. A note on both households records the move, and the whole thing can be undone from History.
- **You still write to them at their old home:** keep them in the household and change their status instead.

If they already have a household in the address book, **Start their own household** says so at the top and offers to move them into it instead of making another one.

## Someone listed twice

A grown-up child is sometimes in the family list at their parents' home **and** has a household of their own. The data checks spot this. They look for the same first name and surname in two households (nicknames like Fred and Frederick count), and for an envelope name elsewhere that names them, even by initial, e.g. "Mr R Jones". Children under 16 (where the birth year is known) are skipped.

**Sort out** on the warning shows both households. For each person, choose:
- **Same person, lives there:** their record moves there, with birthday and notes. If they were listed in both places, the two records are combined into one, and you choose which birthday to keep if they disagree.
- **Same person, lives here:** the copy in the other household is removed instead.
- **Different people:** the warning stops. It comes back only if their names change.

Everything can be undone from History.

## Entering addresses

- **Paste a whole address**, such as one copied from Google Maps, into the box at the top of the address form. It's split into lines, town, county or state, postcode and country for you to check. It understands UK, US, Canadian and Australian layouts, and European ones where the postcode comes before the town.
- **Country** offers a list as you type. Leave it blank for the UK.
- **US states, Canadian provinces and Australian states** go in **County / state**, using the short form (IL, ON, NSW). Labels print them the local way, on one line: "Springfield IL 62704". In Europe the postcode goes before the town: "8117 Bridel". The state is always printed for addresses abroad, even if "Print county" is off.

## Data checks

Every household is checked each time it's shown, so warnings stay up to date: fix the problem and the warning goes away by itself. The checks are:
- no address, no postcode, or a postcode that doesn't look British (add the country if it's abroad)
- on the card list by post but with no address, or hand/post not set
- two households with the same surname and postcode, or the same envelope name
- someone who may be listed in two households (see "Someone listed twice")
- an envelope name that doesn't mention anyone who lives there, or still mentions someone who has passed away or moved out
- someone who was in brackets in the spreadsheet (do they live there?)
- a birthday card by post with no address to send it to

A few notes from the import can't be checked again later, because they're about how the spreadsheet was laid out. They show once, as "From the import: …".

**It's fine** keeps a warning quiet until the details it's about change. Saying "no address" is fine stays quiet until the address is edited, but editing the phone number doesn't bring it back. Warnings you've marked as fine are listed on the household page, where **Check again** turns one back on. Each "it's fine" is recorded in History and can be undone.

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
