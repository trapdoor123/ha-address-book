# Address Book

A private address book for friends and family that lives in Home Assistant. Use it to:

- keep addresses up to date (with history and undo)
- run the Christmas card list
- see upcoming birthdays
- print address labels on Avery J8163 sheets, or on a thermal label printer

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
   - If their household isn't in the address book either, choose "New household for …". It starts with just their name and birthday, and Needs attention reminds you to add the address.
4. **Calibrate the labels.** Go to Settings → Labels → Print a test sheet.
   - Print it on plain A4 at **Actual size / 100%**, then hold it against a J8163 sheet.
   - If the text isn't centred, nudge the offsets and test again.
   - **Font** (Sans serif, Serif or Typewriter) and **Text size** (Small, Medium or Large) are set there too, with a sample. The size is the largest used; long names and addresses shrink to fit. The label printer has its own Font and Text size, under Settings → Label printer; **Sans serif** prints the sharpest there.
   - **Print each card's greeting in the page margin beside its label** writes the names to put in the card on their side in the narrow strip at the left and right edges of the sheet. It needs a printer that prints to the edge of the paper: turn it on, print a test sheet, and check the sample greetings appear in full.

Everything you do is recorded in **History** with your Home Assistant name, and any change can be undone. Each import counts as a single change, so you can undo all of it and import again.

## Envelope names

When the people in a household change (someone joins, moves out, marries or passes away), the household page offers a few envelope names to pick from. A formal version comes first, then less formal ones, e.g.:
- "Mr & Mrs T Jones" and "Mr T & Mrs A Jones"
- "Tom & Ann Jones"
- "The Jones Family", or "Tom & Ann Jones & family" when there are children

The formal versions need titles (Mr, Mrs, Ms…). If someone hasn't got one, the app borrows it from the current envelope name where it can. Otherwise it asks for titles right there. You can always type your own or keep the current one. Envelope names are always one line.

## When someone sets up home

There are two ways to record someone leaving a household. Which one to use depends on where you send their card:

- **They have their own place now, and you write to them there:** open the person and choose **Start their own household**. They move into a new household with their birthday and history, and anyone else who's going with them (a partner, say) can move too. You can add the new address straight away or later. A note on both households records the move, and the whole thing can be undone from History.
- **You still write to them at their old home:** keep them in the household and change their status instead.

If they already have a household in the address book, **Start their own household** says so at the top and offers to move them into it instead of making another one.

## Marriages, partners and separations

On a person's page, **💍 Married or a partner** records a wedding, a civil partnership or a couple. You can also use it to record a marriage that happened years ago, so its anniversary shows up.
- **Who with:** someone already in the address book, or someone new.
- **The date:** any part can be blank. With a day and month, the anniversary appears on the Birthdays page (turn that off if you'd rather not).
- **Names:** keep, take the partner's, double-barrelled, or something else, plus the title (Miss → Mrs). The old name is kept, shown as "(née Lark)", and searching for it still finds them.
- **Where they live:** no change; the partner lives here; they move in with the partner; or a new household together (with an address and Christmas card setting). A household left with nobody living in it is archived, so it doesn't get a card.

**Separated?** on the partnership records a divorce, dissolution or separation with a date. Each person can go back to their earlier surname. If one of them is moving out, you go straight on to **Start their own household** for them. The partnership stays in both people's history, and **Edit** fixes dates or removes a record made by mistake.

Every step is in History and can be undone.

## Someone listed twice

A grown-up child is sometimes in the family list at their parents' home **and** has a household of their own. The data checks spot this. They look for the same first name and surname in two households (nicknames like Fred and Frederick count), and for an envelope name elsewhere that names them, even by initial, e.g. "Mr R Jones". Children under 16 (where the birth year is known) are skipped.

**Sort out** on the warning shows both households. For each person, choose:
- **Same person, lives there:** their record moves there, with birthday and notes. If they were listed in both places, the two records are combined into one, and you choose which birthday to keep if they disagree.
- **Same person, lives here:** the copy in the other household is removed instead.
- **Different people:** the warning stops. It comes back only if their names change.

Everything can be undone from History.

## Entering addresses

A household with a full address (a first line, plus a postcode or town) has a **🗺️ Map** button that opens it in Google Maps. Hand-delivered cards on the Christmas page have one too.

- **Paste a whole address**, such as one copied from Google Maps, into the box at the top of the address form. It's split into lines, town, county or state, postcode and country for you to check. It understands UK, US, Canadian and Australian layouts, and European ones where the postcode comes before the town.
- **Country** offers a list as you type, or tap **▾** to see every country. Leave it blank for the UK. Anything not in the list is saved as typed.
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

## Write a label

**More → Write a label** prints any text you type: a return address, a note for a parcel, a name for a gift. Type up to 8 lines (an empty line leaves a gap), choose how many copies, and print on the label printer or a label sheet. **See how it looks first** shows the label before anything is printed. Afterwards, **Change the text** brings the same text back to edit and print again.

## Birthdays

The Birthdays page lists everyone with a birthday coming up, with "Post by" dates for cards that go by post. When you've sent or given a card, tap **Mark sent** (or **Mark given** for cards by hand). It changes to **✓ Sent**, the row turns green and stays on the list until the day, as a reminder to send a message, but the deadline and Label button disappear. Rows are amber when a card is due within 5 days and red when it's late. Each year starts fresh.

**Gifts and godchildren.** On a person's page, **For their birthday we also give** and **At Christmas we also give** record a usual gift (such as "£10"); they're shown with the birthday and on the Christmas list. **Godchild or godparent** adds a badge such as "Sam's godchild" wherever the person is listed. For **Whose?**, type a name and pick the person from the address book (add yourselves to your own household so you can be picked). Their page then lists their godchildren and godparents.

**No birthday** lists everyone living in a household whose birthday you don't have yet, grouped by household. Type in a day and month (the year is optional) and tap **Save**; the person drops off the list. Not knowing someone's birthday is normal, so it's never shown as a warning.

## Christmas

On the Christmas page, choose **Start Christmas 2026**. This copies everyone on the card list into this year's checklist.

Once Christmas has started, anyone you put on the card list joins this year's checklist too: when you add the household, edit it, or tap **Add to card list** on its page. For a one-off card, tap **Send them a card this year** on the household's page instead; they aren't kept on the list for future years. **➕ Add** at the top of the Christmas page does the same from there.

- Tick **written**, **posted/given** and **got one** as you go.
- If you give someone a Christmas present as well as a card (money for the children, say), fill in **At Christmas we also give** on their page. It shows under the household's card on the Christmas list, with a count and total at the top and a **🎁 Gifts** filter.
- To find someone quickly (say, when their card arrives), type part of their name, town or postcode in the box above the filters. It searches everyone on this year's list.
- **Print labels** makes a sheet for every posted card that doesn't have a label yet.
- The deadline banner shows the last posting dates and how many cards still need to go.
- **Review** (after Christmas) lists who you sent to but didn't hear from, and who sent you a card you didn't send back.

Last posting dates are read from Royal Mail's website. From 1 September the add-on checks once a week until this year's dates appear (usually in October), then stops until next year. You can see the dates, change them, or check again straight away in Settings. A date you enter yourself is never overwritten.

## Labels

When labels are ready, the PDF shows on the page. **Print** prints it (choose A4 and Actual size / 100%) and **Download PDF** saves a copy. If neither works in your browser, use **Open the PDF in a new tab**.

You can print labels from several places:

- a household page
- a birthday
- the Christmas page
- More → Print labels, which lets you pick several households

When you print, you can change the name on any label just for that print, and choose which position on the sheet to start from. The app remembers where the last sheet finished, so a part-used sheet gets used up.

Opening the PDF in the Home Assistant phone app hands it to your phone's PDF viewer. For label sheets, printing from a computer is usually the easiest.

## Label printer

A thermal label printer prints labels straight from the add-on, from your phone or anywhere else, with no PDF. Printers that speak **TSPL** (Jadens, Rollo, TSC, Xprinter and most 4-inch shipping-label printers) work; **ZPL** (Zebra and compatibles) is included but hasn't been tried on a real printer yet.

**Setting it up (USB):**

1. Plug the printer into the computer that runs Home Assistant and switch it on.
2. If Home Assistant runs in a virtual machine, pass the printer's USB device through to the VM. With libvirt, match it by vendor and product ID and use `startupPolicy='optional'` so Home Assistant still starts when the printer is off. Settings → System → Hardware should then list it, usually as `/dev/usb/lp0`.
3. Let the printer learn the labels whenever you load a new size, or it may print across two labels. On a Jadens, hold the top button for about 5 seconds until **one** beep; it feeds a couple of blank labels and stops at the tear-off point. Other printers have a similar "calibrate" step.
4. Restart this add-on, then go to Settings → **Label printer**: tick **Use a label printer**, pick the USB printer, and enter the label size that's loaded (for example 102 × 51 mm).
5. Tap **Save and print a test label**. The box should sit evenly inside the label; if it doesn't, nudge it with **Move right** / **Move down** and print again. Raise **Darkness** if the print is faint.

**On the network instead:** choose **Network** and enter the printer's IP address (give it a fixed one in your router) and port, usually 9100.

Once it's set up, every **Print labels** page asks where to print: **Label printer** or **Label sheet (PDF)**. It remembers your last choice. The labels page shows a preview of how the labels print, and **Print again** resends them. A sheet you've already made can also be sent to the label printer.

**Switching the printer off (virtual machines):** turning the printer off unplugs it as far as the host is concerned, and libvirt doesn't pass it back to the VM when it comes back on. Printing then says there's no printer at `/dev/usb/lp0`. To attach it again by hand, run this on the host, using the same XML file you used to pass it through (`virsh list` shows the VM's name):

```
virsh detach-device <vm-name> printer.xml --live
virsh attach-device <vm-name> printer.xml --live
```

If the first command says the device isn't there, just run the second. Use `--live` only, so the VM's saved settings aren't changed. Then tap **Print again**; if it still can't find the printer, restart this add-on.

To have the host do this every time the printer is switched on:

1. Copy the XML file to `/etc/libvirt/printer.xml`.
2. Save this as `/usr/local/bin/label-printer-reattach`, put in your VM's name, and make it executable with `sudo chmod +x /usr/local/bin/label-printer-reattach`:

   ```
   #!/bin/sh
   sleep 2
   virsh -c qemu:///system detach-device <vm-name> /etc/libvirt/printer.xml --live 2>/dev/null
   virsh -c qemu:///system attach-device <vm-name> /etc/libvirt/printer.xml --live
   ```

3. Save this as `/etc/udev/rules.d/90-label-printer.rules`, all on one line, with your printer's vendor and product IDs from `lsusb` (these are a Jadens JD-168BT's):

   ```
   ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="09c6", ATTR{idProduct}=="0245", RUN+="/usr/bin/systemd-run --no-block /usr/local/bin/label-printer-reattach"
   ```

4. Run `sudo udevadm control --reload`, then switch the printer off and on, wait a few seconds and print a test label.

The rule hands the work to `systemd-run` because udev stops slow jobs it starts itself.

## Notifications

In Settings → Notifications, enter your phone's notify service, e.g. `mobile_app_your_phone`. To find it, go to Developer tools → Actions and search for "notify". The add-on uses it to tell you when this year's Royal Mail posting dates are published.

## Your data

- Data is stored in the add-on's own folder, and Home Assistant backups include it.
- Settings → Your data has Excel and CSV exports, plus a full JSON backup:
  - **Addresses**: one row per household, in the same layout as the spreadsheet import (the people in one column, and whether a Christmas card was sent and received each year). It can be imported again.
  - **People**: one row per person or pet, with birthdays, gifts and godchildren.
  - **Birthdays**: the layout the birthdays import reads.
  - The Excel file has Addresses and People on two sheets.
- You can restore from a JSON backup on the same page.
- Deleted households and people go to the **Bin** first.
