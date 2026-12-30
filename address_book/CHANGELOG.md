# Changelog

## 0.2.31

- **Sharper text from the label printer.** The sans serif font is now one designed for printing in whole dots (Bitstream Vera), so every straight stroke of a letter is the same thickness. Before, strokes came out 2, 3 or 4 dots wide depending on the letter, which made the text look lumpy. Lines of text are also placed on whole dots. Letters are about the same size as before, but the shapes are a little different. Serif and Typewriter keep their designs, and label sheets are unchanged

## 0.2.30

- Search boxes show a **×** to clear them whenever there's text in them, without tapping into the box first. Clearing updates the list straight away

## 0.2.29

- **Tidier Christmas cards.** The actions under each card are one row of small buttons across the full width: **🏷️ Print label** (or **Label printed ✓**, which prints it again), **Switch to hand** or **Switch to post** for this year, and **⋯** for the rest: how they get a card every year, **Not sending this year**, and the label mark

## 0.2.28

- **When someone passed away.** Setting a person's status to **Passed away** shows **When they passed away** (day, month and year, any of which can be left blank). The household page shows it, as in "Passed away 3 March 2026", and so does the People export

## 0.2.27

- **Exports laid out like the spreadsheet import.** Settings → Your data:
  - **Addresses (CSV)** and the Excel file's **Addresses** sheet have one row per household: envelope name, address, Christmas card and delivery, the people in one column (with (d), (dog) and so on), birthdays, and a **Sent** and **Received** column for each Christmas. The file can be imported again, with the columns matched automatically
  - **People (CSV)** and the Excel file's **People** sheet have one row per person or pet: birthday, year born, what's sent for their birthday, birthday and Christmas gifts, godchild or godparent, and previous surnames
  - **Birthdays (CSV)** is in the layout the birthdays import reads
- The spreadsheet import recognises an **Envelope name** column and uses it as it is

## 0.2.26

- **Switch a card between post and hand delivery in one tap.** Each card still to go on the Christmas list has **📮 Post it instead** or **🤝 Deliver by hand instead**. It changes this year only (the household's usual way stays the same; **More options** can change that too), and the page goes back to the card in its new group. A label already printed is marked to print again, since a hand-delivered label has no address

## 0.2.25

- **Archived households leave this year's Christmas.** A household archived after Christmas has started no longer appears in the cards to send, the post and hand lists, the counts or the label runs. Under **All** it's marked **Archived**. A card already sent or received stays recorded, and unarchiving brings the card back

## 0.2.24

- **Big label printer jobs no longer show a false "Not printed" warning.** A long run goes to the printer in bursts as it prints, and the add-on gave up if the whole job took more than 20 seconds, even though the printer went on to print every label. Now it only reports a problem if the printer takes nothing at all for 20 seconds, and says so if it stops partway through

## 0.2.23

- Birthday **Gift**s get a **Post by** date on the Birthdays page, worked out the same way as for a card by post, and turn amber and then red as it gets close or passes

## 0.2.22

- On the Birthdays page, people whose birthday greeting is **Gift** have a **🏷️ Label** button too, for posting the present. **Message only** still has no label, as nothing is posted

## 0.2.21

- **Whose godchild or godparent** is now picked from the people in the address book: type a name and choose from the matches. That person's page lists their godchildren and godparents, and if they're renamed the badges follow. A name typed in before stays as it is until a person is picked

## 0.2.20

- **Birthday gifts.** A person can have **For their birthday we also give** (such as "£10" or "a book token"). It's shown on the Birthdays page next to their birthday, and on the household page
- **Godchildren and godparents.** A person can be marked as a **Godchild** or **Godparent**, with whose (a first name). It shows as a badge, such as "Sam's godchild", on the household page and the Birthdays page. Names already used are offered as one-tap choices

## 0.2.19

- **Christmas gifts.** A person can have **At Christmas we also give** (such as "£20") on their page. The Christmas list shows it under the household's card ("🎁 Pip £20, Kit £20"), the top of the page counts the gifts to give with the total in money, and a **🎁 Gifts** filter lists just those cards. The household page shows it next to each person. Only people who live in the household are included

## 0.2.18

- Settings: the example greeting under the side-margin option uses made-up names

## 0.2.17

- **Greetings beside the labels.** A new option in Settings → Labels prints each card's greeting (the names to write in the card) on its side in the narrow page margin next to its label, on label sheets. It's for printers that print to the edge of the paper, and the greeting stays on the backing sheet when the label is peeled off. It can also be ticked or unticked on each print run, and **Print a test sheet** shows sample greetings so you can see whether your printer reaches the edge. Pet emoji are left out, and very long greetings are shortened to fit

## 0.2.16

- The Christmas label buttons (posted, overseas and hand-delivered) only count and print cards that haven't gone yet. A card already marked as posted or given without a label is left out, so the overseas button matches the cards listed under **Overseas post**. That card's own **Print label** button still works

## 0.2.15

- **Find someone on the Christmas list as you type.** A box above the filters on the Christmas page narrows the list to matching cards (envelope names, people's names, town or postcode) across everyone on this year's list, whichever filter is chosen, so a card that's arrived can be ticked off with **Got one** straight away. Tapping the box brings it to the top of the screen, clear of the keyboard
- **Add to this year:** type a name, town or postcode to find the household instead of scrolling a long list, and a clear **Add to Christmas** button. After adding, the page goes to the new card

## 0.2.14

- **Adding a household to this year's Christmas.** A household put on the card list (when it's added, by editing it, or with **Add to card list**) also joins this year's Christmas if it has already been started, with its hand or post setting
- A household page has **🎄 Send them a card this year** while they aren't on this year's list, for a one-off card without putting them on the list for future years
- The Christmas page has **➕ Add** at the top, which jumps to **Add to this year** at the bottom

## 0.2.13

- **Write a label** keeps blank lines between lines of text, so a gap typed into the text appears as a gap on the label (label printer and label sheets). Blank lines at the very top or bottom are left off

## 0.2.12

- **Write a label** (More → Write a label, or from Print labels): type up to 8 lines and print them on the label printer or a label sheet, with a number of copies. **See how it looks first** previews a label-printer label before printing; **Change the text** on the finished job brings the text back to edit

## 0.2.11

- **No birthday** on the Birthdays page lists everyone living in a household whose birthday isn't known, grouped by household, with a quick day / month / year entry for each person. Passed-away and moved-out people, pets and archived households aren't included. Each save is in History and can be undone
- The selected filter on the Birthdays and Christmas pages stays in view on narrow screens

## 0.2.10

- **This year's Christmas card on the household page.** While a Christmas is running, a household's page shows **Written**, **Posted**/**Given** and **Got one** for this year, the same as on the Christmas list, so a card that's just arrived can be ticked off straight after searching for the sender. A household that isn't on this year's list has **Got one** too, which adds them to this year as "card received"
- **Earlier years folded away:** the household page lists the last two Christmases, with the rest under **N earlier years**

## 0.2.9

- On the Christmas list, a posted card whose address has no street or postcode yet shows **Add the address to print a label** (opening the household's address) where the **Print label** button would be

## 0.2.8

- **Search as you type from any page.** Typing two or more letters in the search box at the top lists matching households underneath it (name, town and postcode); tap one to open it. With more than eight matches, **See all results** opens the full list. Enter still opens the full list, and on the Households page the list itself updates as you type
- The add-on docs no longer mention features planned for later versions

## 0.2.7

- **The label printer has its own Font and Text size**, under Settings → Label printer, with a sample. The ones under Settings → Labels apply to label sheets only
- Help text in Settings only describes how things work, without referring to earlier versions

## 0.2.6

- **Print one card's label** straight from the Christmas list: each card has a **🏷️ Print label** button, so a single card (say, one going overseas early) can be printed before the main run. Once printed it shows **Label printed** with **Print again**, and the bulk buttons leave it out. Hand-delivered cards get a name-only label with the "By hand" option
- **Overseas labels on their own:** when there are UK cards still to label too, the Overseas post group has a **Print N overseas labels now** button, since overseas cards have to go first

## 0.2.5

- **Label text is a notch smaller** by default, and now adjustable: Settings → Labels has **Text size** (Small, **Medium**, Large; Large is the old size) and **Font** (**Sans serif**, Serif, Typewriter), with a sample. The size is the largest used; long addresses still shrink to fit
- Both apply to label sheets and the label printer, which now uses the same letter shapes as the sheets (fonts that come with ReportLab, so nothing extra to install)

## 0.2.4

- **Print labels again.** If a sheet goes wrong, **Need to print labels again?** on the Christmas page marks this year's printed labels as not printed (posted, by hand, or all), so the print buttons pick them up again. Only the label marks change: written, sent and received ticks stay as they are. It's one change in History, so it can be undone
- **"By hand" on hand-delivered labels.** When printing labels for hand-delivered cards, an option (on by default) writes **By hand** in the top-right corner. The name and address move down to make room. Works on label sheets and the label printer

## 0.2.3

- **Labels for hand-delivered Christmas cards.** The Christmas page now has a second button, **Print N labels for hand-delivered cards**, next to the one for posted cards, so the two come out as separate batches
  - Hand-delivered labels carry **just the name** by default, and people without an address get one too. **Add the addresses too** on the next page puts the addresses back
  - Like the posted button, it only picks up cards that don't have a label yet
- Any label batch can now be switched between name and address, and **Just the names**
- Label names and titles are capped in length

## 0.2.2

- The Christmas page's label button now says what it prints: **Print N labels for posted cards**. It has always left out hand-delivered cards and cards that already have a label; a note under it now says so

## 0.2.1

- **Fixes 0.2.0 failing to open** ("500 Internal Server Error" on every page). When Home Assistant built 0.2.0 it installed a newer version of a library FastAPI uses (opentelemetry-api 1.46.0), which changed how FastAPI's request logging has to call it. Every library the add-on uses is now pinned to an exact version, so the add-on always gets the versions the tests ran against

## 0.2.0

- **Label printer.** Address labels can now go straight to a thermal label printer, over USB or the network, from every place labels are printed (households, birthdays, anniversaries, Christmas, More → Print labels)
  - Works with printers that speak **TSPL** (Jadens, Rollo, TSC, Xprinter and most 4-inch shipping-label printers); its commands were checked on a Jadens JD-168BT. **ZPL** (Zebra) is included but not yet tried on a real printer
  - Settings → **Label printer**: USB printer or IP address and port, printer language, label size and gap, resolution, nudge right / down, darkness, upside down, and **Save and print a test label**
  - The Print labels page asks **Label printer** or **Label sheet (PDF)** and remembers your choice. Printing on the label printer doesn't move the sheet's start position
  - The labels page shows a preview of how each label prints, and **Print again** resends them. A PDF sheet can be sent to the label printer too
  - If the printer can't be reached, the message says so (in amber) and nothing else changes
  - The add-on now asks Home Assistant for USB access (`usb: true`), so it can use `/dev/usb/lp*`
- **Backups**: Home Assistant now stops the add-on for the few seconds a backup takes (`backup: cold`), so the database is always saved in a consistent state

## 0.1.23

Security and bug fixes from a full code review.

- **Empty the Bin** no longer fails with an error when a binned household still has people, cards, Christmas entries or partnerships in it
- **Merging two records for the same person** now carries across their partnerships, name changes, birthday card ticks and mailings, instead of leaving them on the removed record
- **Undo** no longer reports a false "changed again" conflict for a change that edited the same thing twice (for example two people moving out of one household)
- **Impossible dates** (31 February, month 13 and so on) are refused in people, partnerships, posting dates, house moves and the birthday CSV import, so they can't break Home, Birthdays or Christmas. 29 February birthdays still show on the 28th in other years
- **Labels**: lines that fit are no longer shortened, and lines that don't now end with "…"
- **Birthdays**: unticking a sent card turns the row back from green straight away
- The "are you sure?" prompts on the Excel and birthday imports now actually appear
- Australia and other countries typed in capitals now match Royal Mail's posting dates
- Exports: CSV cells that a spreadsheet could run as a formula are made safe; Excel exports store them as plain text (phone numbers like +44 are unchanged)
- Hardening: Home Assistant notification names, redirects, the ingress path, upload sizes, label counts, backup restores and page parameters are all checked before use

## 0.1.22

- **Last posting dates** on Home and the Christmas page are now a tidy list instead of big coloured blocks: the date first, then the service or destination on one line (long country lists are shortened to "Belgium, France +5"; the full list shows on hover), then how many cards are still to go. Deadlines within 3 days get a red edge, passed ones are greyed

## 0.1.21

- **Home page "Coming up"** now matches the Birthdays page: the same **Mark sent** button and green / amber / red rows, so cards can be ticked off from Home
- The Christmas deadline banner keeps "1 to go" on one line, and "1 card sent" is no longer "1 cards"

## 0.1.20

- Labels that started with a small letter now start with a capital: on the Christmas page (Options, Every year, Written, Posted / Given, Got one, and the Cards / Written / Sent / Received counts), "Turns 30" on Birthdays, Clear on the search, and the import preview counts

## 0.1.19

- Birthdays page: the button now says **Mark sent** (or **Mark given**) until you tap it, so it can't be mistaken for "already sent". Once tapped it shows **✓ Sent** in green

## 0.1.18

- Birthdays page: the button now reads **✓ Sent** (or **✓ Given** for cards by hand), with no emoji
- Rows are coloured: **green** once the card has gone, **amber** when it's due within 5 days (the post-by date, or the birthday for cards by hand), **red** when it's late ("Late: post by …")
- The Label button and post-by date disappear as soon as a card is marked sent

## 0.1.17

- **Birthday cards: sent / given.** On the Birthdays page, each card birthday (card by post, card by hand, or gift) has a 📮 sent, 🤝 given or 🎁 sent button. Tap it once the card has gone. The person stays on the list as a reminder to send a message on the day; the "Post by" deadline and Label button go away. The Home page shows "✓ card sent". It's tracked per year, recorded in History, and can be undone

## 0.1.16

- **Posting dates table** fits on a phone without scrolling sideways. Where each date came from ("from Royal Mail", "built in", "set by you") now shows under its name
- Dates read from Royal Mail are tidied: no ®/† marks, and Parcelforce rows (which only show product codes such as "express48") are left out. Tap **Check Royal Mail now** once more to tidy the dates you already have. Dates you've set yourself are never touched

## 0.1.15

- **Royal Mail check:** the add-on now asks for the page the way a normal browser does (browser headers, HTTP/2), and tries Royal Mail's second "last posting dates" page if the first one refuses. Royal Mail may still block it; the built-in dates are used if so
- Settings: the "Built in" label on posting dates no longer gets cut off

## 0.1.14

- Who lives here: "Married to …", "Civil partner of …" and "Partner of …" now start with a capital letter

## 0.1.13

- **Check Royal Mail now** runs in the background and shows the result on the Settings page ("Checking Royal Mail… this can take up to a minute"), then refreshes the dates. This is meant to fix the "400 Bad Request" seen in the Home Assistant app
- Problems reaching Royal Mail are reported in one short line, e.g. "the site answered 403". The full detail goes to the add-on log
- Every button that saves something now sends at least one form field. Some browsers and web views mishandle completely empty forms

## 0.1.12

- **Envelope name suggestions** now always lead with a formal version ("Mr T Jones", "Mr & Mrs T Jones", "Mr J Brown & Ms A Green"), followed by a few others to pick from: first names, "The Jones Family", and "& family" versions when there are children
- A recorded couple is used for the envelope ahead of anyone else living there
- Missing titles are borrowed from the current envelope name where possible. If they can't be, you can add titles right there to get the formal versions
- If the envelope names people who aren't listed in Who lives here (often the case after the import), the app says so
- **Start their own household** offers the same choices for the new envelope name

## 0.1.11

- The **People** tab is now called **Households** (🏘️), because that's what it lists. Its page title and the "‹ Households" back link match

## 0.1.10

- **Birthday import:** for someone whose household isn't in the address book yet, choose **New household for …**. It makes a placeholder household with just that person and their birthday, to fill in later. Needs attention reminds you to add the address, and the household isn't put on the Christmas list until you say so

## 0.1.9

- **Country picker fixed:** the country list now opens when you tap ▾ or start typing, in every browser and in the Home Assistant app. It uses the app's own list instead of the browser's, which didn't appear for some people. Arrow keys and Enter work too, and tapping a box that already holds a country shows the full list so it's easy to change

## 0.1.8

- **Marriages, civil partnerships and couples:** record them from a person's page, with a date, name changes (the old name is kept and searchable, shown as "née …"), and where they'll live, including a new household together. Partners show in Who lives here
- **Separations and divorces**, with an optional return to an earlier surname and a link straight on to Start their own household for whoever moves out
- **Anniversaries** of current marriages and partnerships show on the Birthdays page, with a label button
- **Label PDFs** now show on the page with **Print** and **Download** buttons. This fixes "401: Unauthorized" when opening the PDF from inside Home Assistant. Exports and backups download the same way
- **Search as you type** on the People list
- **🗺️ Map** links to Google Maps for complete addresses, including hand deliveries on the Christmas page
- Ages appear in brackets after the birthday, e.g. "9 January 1992 (34)"
- History describes people moving between households, and partnerships

## 0.1.7

- **Who lives here** shows each person's age after their birthday ("age 30"), or "about 19" when the birth year is only an estimate

## 0.1.6

- **Someone listed twice:** a new data check spots a person who's in the family list at one home and also has a household elsewhere, whether they're listed there too or just named on the envelope (even by initial). **Sort out** moves their record there, or combines the two records, and can be undone
- **Start their own household** warns if the person already seems to have a household, and offers to move them into it
- New check: two households with the same envelope name
- **Paste a whole address** (e.g. from Google Maps) and it's split into the address fields
- **Country** suggests names as you type. Typed names are tidied up, e.g. "usa" becomes United States
- Labels lay out US, Canadian and Australian addresses the local way ("Springfield IL 62704") and always print the state; European addresses put the postcode before the town

## 0.1.5

- **Start their own household:** move a person (and anyone going with them) out of a household into a new one of their own. Their birthday and history go with them, both households get a note, they can be added to this year's Christmas, and it's one step to undo

## 0.1.4

- Data checks are worked out every time a household is shown, replacing the "Check import" tag. Fix something and its warning disappears
- **It's fine** on any warning keeps it quiet until the details it looks at change, and it's recorded in History
- New checks: duplicates (same surname and postcode), an envelope name that doesn't match who lives there or still names someone who has passed away or moved out, people who were in brackets in the spreadsheet, birthday cards by post with no address, hand/post not set
- Import notes that can't be re-checked later are kept on the household until dismissed
- "To check" becomes **Needs attention**. Existing "Check import" tags are removed on update

## 0.1.3

- Rows hidden in the Excel sheet import like any other row again (the 0.1.2 change is removed)
- An age written in the family list, e.g. `Morgan (11 in 2018)`, is kept as a note and used to estimate the birth year (it may be a year out until a real birthday is added)

## 0.1.1

Import fixes:
- Recognises European addresses written with a country prefix on the postcode (e.g. "L-8117") and formal country names such as "G.D. de Luxembourg", so they're no longer flagged as missing a UK postcode
- Several markers can share one bracket in the family list, e.g. `Rex (dog, d)`
- Fixing a family list in the import preview now clears that row's warnings, so it isn't tagged "Check import" unnecessarily
- Gift amounts in the notes (e.g. "£20 xmas") are kept as a note without flagging the row

## 0.1.0

First version.

- Households, addresses (with "they moved" history), people and pets with status and birthdays
- Envelope-name suggestions when the people in a household change
- Excel/CSV import with column matching, smart parsing, preview and one-step undo
- Birthday CSV import with name matching (used for the one-off Todoist migration)
- Christmas seasons: written/sent/received tick-offs, review list, Royal Mail last posting dates fetched automatically (weekly from September until found, then once a year)
- Upcoming birthdays with post-by dates (Monday–Saturday delivery, UK bank holidays skipped)
- Avery J8163 label PDFs with start position, name overrides and calibration
- Audit log with the Home Assistant user, undo, Bin, Excel/CSV/JSON export and JSON restore
