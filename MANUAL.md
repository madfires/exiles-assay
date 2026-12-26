# Exile's Assay

Checks Path of Exile 2 items locally when you press Ctrl+C on them, and tells you by sound and overlay whether to vendor, list, investigate or craft.

## Start

1. Double-click **START.cmd**. The first start creates a private `.venv` in this folder and downloads the interface library (about 80 MB). Later starts skip that step.
2. Set the game to **Windowed Fullscreen**. Exclusive fullscreen can hide the overlay.
3. Hover an item and press **Ctrl+C**. For exact affix tiers and roll ranges, use **Ctrl+Alt+C**.

Closing the window leaves the app running in the system tray. Quit from the tray icon.

| Sound | Meaning | Default rule |
| --- | --- | --- |
| Click | Vendor it | Estimated below 5 ex, with some safety margin |
| Quiet beep | Look before you vendor it | A rare that is probably cheap, but has a chance of 3% or more to be worth 10 ex. The card says "Maybe worth a chaos, look it up". Most of these are cheap |
| Beep | List it for a few exalts | About 4 to 5 ex and up, or a chance of 18% or more to be worth 10 ex |
| Chime | Investigate | About 5 chaos and up |
| Anvil | Craft on it | One more craft should pay after the cost of the orbs, and reaches 0.5 div or more when it works. Also bare bases that sell for 15 ex or more |

Every limit is in **Settings**, with a sensitivity slider that shows how your recent items would have sounded.

If an item is worth a chime today, it chimes even when it is also a good craft. The card then shows both. Crafting advice is one step at a time: craft, then copy the item again. The prices of orbs and omens come from poe.ninja. How often each affix comes up is an estimate, because the game does not publish it.

## How a price is made

1. Every line is matched to its affix and tier in the full patch 1.0 table (2,025 affix tiers, 1,787 bases). Merged lines from a plain copy are split back into their affixes.
2. Each slot has a starting price, and each affix multiplies it by what that affix is worth on that slot. Better tiers count for more than the average, weak tiers for much less, and a top tier earns a premium of its own.
3. 63 combos add a bonus when the right affixes sit together. These make up the tier list.
4. Armour is also judged on its total defence against the best possible piece of its type, and weapons on their damage against a top weapon of their class. "Elemental damage with attacks" counts as damage, although the tooltip DPS leaves it out.
5. Affixes that serve the same build add a bonus. Amulets and sceptres that can be worn before level 65 are also judged against what a character of that level can have. What both are worth is fitted to sold items.
6. Base tier, extra sockets, quality and corruption adjust the result. A weak armour base costs the defence affixes most. Skill levels, movement speed and resistances keep more of their value, because they work the same on any base.
7. For rares, the collected listings then have their say. Better ones show what the item is not worth more than, weaker ones what it is not worth less than, and close ones how far off the first six steps are for such items. Small decision trees, fitted on the listings and on real sales, weigh all that.
8. Exchange rates scale it. Cheap items stay priced in exalts and good items follow the divine.

The tier list is produced by the same code that prices your items, so the two cannot disagree.

## What is measured and what is estimated

- **Sold items:** the values for weapons, wands, staves, sceptres, quivers, foci, rings, amulets, gloves, boots, helmets and body armour are adjusted to 776 rares that left the market within 24 hours at 1 to 5 divine (poe2fun.com sale history, 22 December 2026). That site infers a sale when a sensibly priced listing disappears, so some were not real sales. The sample covers the most traded bases, mostly energy shield types for armour.
- **Listings:** affix multipliers from poe2way.com samples of roughly 4,300 to 7,200 instant-buy listings per page. That site labels them estimates. Belts rest on these alone.
- **Bare bases:** cheapest asks from poexile.tools (20 December) and listing medians from poe2way.com (22 December), for the bases those sites cover. Socketed bases are priced at half the cheapest ask, because many asks sit at a round 1 divine. Other bases, and all plain rings, amulets and belts, are estimates.
- **White items:** 21 bases are priced at what the ten cheapest ask, from pages collected on 23 December. Other good bases at item level 82 say "Look it up", because nobody has collected them yet.
- **Chance bases:** a white base is pointed out when a unique on it goes for 3 divine or more on poe.ninja. The card names the unique, but does not know the odds, or whether an Orb of Chance can make that unique at all.
- **Carried over:** the same affixes on other armour types, staves (from wands), and maces, spears, quarterstaves, daggers and similar (from swords).
- **Estimated:** starting prices, most combo bonuses, shields, everything below 1 divine and above 5 divine. No public source shows sold prices for cheap rares, so that is where your own prices help most.
- **Reddit:** could not be searched, so nothing here comes from it.
- **Craft odds:** counted from the affixes that can roll, not published weights.

**How good is it?** Each sold item was priced by a version of the model that had not seen it. Of the 776, 80% chimed, 17% beeped, 1% got the anvil and 2% would have been vendored. Version 1.1 vendored 7% and chimed on 45%. The exact number is much rougher than the sound: about a third landed within three times the real price, and the estimate was usually too low. When it chimes, search trade before you name a price.

## Real prices for your item, in ten seconds

1. Copy the item in the game, then choose **Search trade** on the card. The official site opens in your own browser with a comparable search filled in.
2. On the results page press **Ctrl+A**, then **Ctrl+C**.
3. The app reads every listing on that page, and shows what the closest ones ask. Asking prices change no estimate.

If the search finds little, loosen a filter first. If the app says "No listings read", it saved the page text to `user/last-page.txt`.

## Teaching it your prices

**How sure is it worth 10 ex?** On rares with a real chance, the card says how likely the item is worth 10 exalted or more, from your collected listings: near twins, better ones that are cheaper, and how far off the affix table was there. From 50% up it is never priced below 10 ex. On listings the app had not seen, 99 of 100 claims of 90% and up were right, and 95 of 100 on whole searches it had not seen. Claims of 50 to 70% were right about two times in three. The yardstick is asking prices, not sales.

**The accuracy meter** next to the item's name says how often prices like this one were within 2x of the going asking price, tested on listings the app had not seen. "1 ex or less" is a promise: 99% of what was worth 10 ex or more never got that label. When there is little to go by, the app shows its best guess, such as "1 to 2 ex", and the chance of 10 ex. The sounds then stay on the careful side. Uniques, bare bases and plain blue items have no meter, because nobody measured them.

The app comes with about 18,800 collected listings (stats and asking price only). Better, weaker and close ones set the price together. The card then says what to ask, and a lower price for a quick sale, which is a guess. **No close listings known** means the price is an estimate: compare on trade first.

Copying items, priced or not, and copying trade pages never changes an estimate, unless learning mode is on. Only results you confirm do, and they only move similar items of the same kind, however many there are.

- **Copy a priced item once** that is not in My shop yet, and the popup asks if it is yours. **Add to My shop** keeps it at the price on it. Without that click nothing is kept.
- **Copy twice quickly** (Ctrl+C, Ctrl+C within a second, 0.6 seconds in learning mode) does the same without a click: a priced item from your shop tab goes into **My shop** at that price. Any later copy with a price on it, single or double, counts as not sold yet, and a changed price is taken over. A copy without a price does not count, because the item is not for sale then. **Not mine** on the popup takes it back. An item without a price is not memorized. Can be switched off in the settings. Works for rares, blues and uniques.
- **Memorize** on the popup remembers an item you put up for sale, with your price. Copy it again and the popup shows how long it has been up, with **Sold** and **Didn't sell**. The **My shop** page has the same buttons, for items that are gone. The app counts how long it was up. Sold within a day means it was worth at least that, so similar items go up and never down. Sold later means it was worth about that. Didn't sell lowers them, more the longer it was up. If you lower a price, the old one counts as not sold. An asking price alone teaches nothing. Undo takes either back.
- **Record price** (Last item page, or the list in the Memorize window) after you sell or buy something. Choose sold, bought or did not sell. Without a time, a sale counts as: worth about that.
- **Set price** on a tier list row.

**Blue items to craft on** are priced from your own searches for them (amulets, sceptres, wands, crossbows, bows, quarterstaffs, boots, quivers, rings, gloves and body armours with top rolls, and nine kinds of weapons with 135% or more physical damage). One tier less can cost a hundred times less, so the app compares tier by tier. When every listing at least as good is better by a tier or an affix, the price lies between what they ask and what the search says. If a blue item has top skill levels on a type nobody searched yet, the card shows what such items cost on other types, with a low accuracy. A strong affix on a kind of blue item nobody looked up says "Strong affix, look it up". That is no price, only a reminder, and it will often be a false alarm.

**Search:** Ledger, My shop, Tier list and Market have a search box. Type a few words in any order: a name, a base, an affix, or a verdict in the ledger. Ctrl+F jumps to it, Esc empties it.

**Find similar** on the popup shows up when the app is unsure about an item that may be valuable. It stays in the game: it turns learning mode on, and a small guide shows what to enter in the game's market, step by step, with your own item's numbers. It names the three stats that count most on your item, with minimums a little below yours, then looser ones for when fewer than ten results come up. How much looser, and which stat to leave out first, depends on the item type: on what each stat is worth there and how scarce it is. The best stat and skill levels always stay. Copy the ten cheapest results with Ctrl+C, and the popup says what your item is worth by now. "Don't show the steps again" leaves one page with only what to enter. The **Learning** page shows the guide again, brings the steps back, or turns the button on the popup off. **Last item** has the button for any item. Alt+Shift+click on your item opens the market with some of it filled in, with a maximum too. Empty the maximums, since they hide better items that may be cheaper, and set the minimums from the guide.

**Learning mode** (tray menu or the **Learning** page, which explains it) is off at every start. While it is on, priced listings you copy change the price of like items only. **Uniques:** three listings of the same unique, the third cheapest becomes the price, up or down. **Rares:** three similar listings on the same kind of base move a price up or down. The app looks at how far off it was on them, what the closest ones ask, and whether better items are cheaper or weaker ones dearer. The app is careful with dear copies, and single ones raise a price 6 times at most. A whole trade page, sorted cheapest first and without a minimum price, counts most. Your own items are skipped. Copy the cheapest ones first: three dear copies of a unique become its price. The same listing at the same price counts once. **Copy your own item first**, without a price or from your shop. From then on every listing you copy says what your item is worth by now, or how many are missing. The count belongs to that item, so other copies in between do not reset it, and a listing that is too different says so. The card also says what the price was without them. What it learned stays until you remove it, also after an update. Copies older than a week only count where you have fewer than three newer ones, and the card says so. Each page can be removed again. A sale you confirmed counts before any of it, for rares. **White items:** the same base with the same item level step (75, 80, 81, 82) and sockets. The third cheapest is the price, and lesser ones say what it is worth at least. **Blue items:** any base of the kind with the same skill levels. Those with a second affix as good are the most it is worth, plainer ones the least, so the three need not be the same. Copy the page sorted cheapest first, or at least ten listings: from three copies a price is within 2x about half of the time, and it errs high. **Items the app knows already:** it comes with listings of many kinds, and there your copies join those and do not replace them. Blue copies are counted among the collected ones, a white base is raised to the cheapest copy at most, and a rare moves only part of the way unless three copies are close to it, or three better ones are cheaper. Where the app knows nothing, your copies decide. A week after its own listings were collected, yours count more (that week is a guess).

Old prices fade: they count half after two weeks. **Market** shows the price book and can remove entries.

## Copying several things at once

Turn on **Multi copy** on its page or in the tray menu. Every copy, in any program, is then added to the ones before it. Press **Ctrl+V** once and they are pasted together, with an empty line between them. The next copy starts a new stack, and the clipboard is emptied two seconds after the paste. The page lists what is held, and each copy can be removed. A tick box limits it to PoE 2 items. Items you copy are still priced one by one. The same text twice within a second is held once. It is off at every start, and it does not run next to the CopyStack script.

## Data and privacy

- Evaluating an item uses no network at all.
- Once an hour, the app reads exchange rates and unique prices from its page on GitHub. Turn this off in Settings. They come from poe.ninja, which asks apps that are handed out not to call it from every PC. So GitHub asks poe.ninja once an hour for everybody (`assay/feed.py`).
- Once a day, the app can ask GitHub for the number of the newest version, and says so when there is one. It downloads and installs nothing, sends nothing about you, and can be switched off in Settings. Settings has a link to the page.
- The app reads the clipboard only when it changes, and ignores anything that is not a PoE 2 item or a page of PoE 2 listings. It does not touch the game or its memory, and it presses no keys. Only while multi copy holds something does it check whether Ctrl+V is pressed, and it keeps no other key.
- It never contacts the trade site. Grinding Gear Games does not allow tools to use that site's internal interface, so the app only reads what you copy yourself.
- Your settings, ledger and price book are in the `user` folder. Delete that folder to reset the app.

## Changing it

- `data/values.json` holds every multiplier, combo and starting price.
- Replace the four `.wav` files in `assets/sounds` to use your own sounds.
- Tests: `.venv\Scripts\python -m unittest discover -s tests`
- Jewels, waystones, tablets, gems and currency are outside this version. It reads English item text only.

After a major patch the affix table needs new data. Items with affixes it does not know will beep rather than click.

This product isn't affiliated with or endorsed by Grinding Gear Games in any way.
