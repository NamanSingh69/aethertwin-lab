# Parts for the January lab session

**Nothing here will be ordered (decided 25 December): lab stock and friends only. What replaces each missing part: [`BACKUP_PLAN.md`](BACKUP_PLAN.md).**

Prices are from web search results on 23 Dec 2026 and were **not** checked on the live
pages; delivery of 3-7 days is an estimate, so order by about **27 December** for 5 January. Look in the lab's stock first.

## 1. Buy or find first (small, and each removes a known problem)

| Item | Why | Price seen |
|---|---|---|
| Official Raspberry Pi 27 W USB-C supply | The Pi runs from a 3 A supply and needs a USB current override; the maker recommends 5 V 5 A | [Robocraze](https://robocraze.com/products/raspberry-pi-27w-usb-c-power-supply-white-colour) ₹1,480, [Zbotic](https://zbotic.in/product/official-27w-usb-c-pd-power-supply-for-raspberry-pi-5-whiteplug-type-in/) ₹1,587 |
| White matte foam board, 1000 x 800 mm, 5-10 mm thick, flat | Four-hole calibration board (`docs/HARDWARE_SETUP.md` section 7b) | not looked up; stationery or sign shop |
| M2.5, M3 and M4 screws and nuts, M3/M4 heat-set inserts, thread-locker, cable ties | Rigid sensor mount and strain relief for the L2 plugs | lab stock |
| PETG, 0.6 kg (about 458 g used, estimated) | The printed mount in `hardware_mount/v2/` | lab stock |
| 20 x 20 mm aluminium extrusion with a 6 mm slot, 1 m (cut to 2 x 300 mm); 16 M4 T-nuts, 16 M4 x 12 screws and washers, 4 M4 x 20 screws with lock nuts | Anti-tip bars: without them the cart tips at an estimated 2-2.4 N push | not looked up; lab stock |

## 2. Useful, and the session works without them

| Item | Why | Price seen |
|---|---|---|
| 24-pixel WS2812B ring | Halo LEDs; the board has only ever run without a ring | [Zbotic](https://zbotic.in/product/24-bit-ws2812-5050-rgb-led-built-in-full-color-driving-lights-circular-development-board/) ₹113, [Indian Hobby Center](https://www.indianhobbycenter.com/products/24-bit-ws2812-5050-rgb-led-built-in-full-color-driving-lights-circular-development-board) ₹299 |
| 74AHCT125 (DIP), 330-470 ohm resistor, 1000 uF capacitor, 5 V 2 A supply | Drive the ring safely; see `docs/HARDWARE_SETUP.md` section 6 | [Evelta](https://evelta.com/sn74ahct125n-8ma-buffer-driver-transceiver-ic-dip-14) ₹83 + GST, [Tanotis](https://www.tanotis.com/products/texas-instruments-sn74ahct125n-buffer-74ahct125-4-5-v-to-5-5-dip-14) ₹99; the rest lab stock |
| USB 3 Type-C data cable for the Gemini 336L | The present cable is USB 2, which limits the camera to 640x400 | lab stock |
| TP-Link UE300 USB Ethernet adapter and a gigabit switch | Wired link instead of Wi-Fi, parked runs only | [Reliance Digital](https://www.reliancedigital.in/product/tp-link-ue300-v2-usb-30-to-gigabit-ethernet-network-adapter-kvve0h) ₹999; [TL-SG105E](https://www.flipkart.com/tp-link-tl-sg105e-5-port-gigabit-easy-smart-network-switch/p/itm55326218ebd02) ₹1,699 |

## 3. Battery power: only after the lab says yes to LiPo

It removes the mains cords that trail behind the cart. It costs about ₹8,000 and adds a fire risk that needs the lab's
permission, a charging place and someone present while charging. The cords are workable for this session, so the
recommendation is to **leave it out in January** unless the lab already has a pack and a charger.

| Item | Price seen |
|---|---|
| 4S 5200 mAh LiPo (77 Wh; about 2.5 h at an estimated 23 W) | [Robu](https://st.robu.in/product/bonka-5200mah-35c-4s-lithium-polymer-battery-pack) ₹5,179, [Robocraze](https://robocraze.com/products/bonka-5200mah-14-8v-35c-lithium-polymer-battery-for-rc-models) ₹5,999 |
| Balance charger | [Robocraze](https://robocraze.com/products/imax-b6ac-smart-balance-charger-80w) ₹2,305, [Probots](https://probots.co.in/imax-b6-lipo-battery-balance-charger-80w-lithium-polymer.html) ₹2,500 + GST |
| 12 V converter for the L2 (XL4015) and a separate 5.1 V, 8-10 A one for the Pi | about ₹130-400 and ₹180-500 |
| Fuse (5 A) and holder, switch, low-voltage alarm, LiPo bag, XT60 lead, DC 3.5/1.35 plug | lab stock or not looked up |

Set both converters with a multimeter **before** anything is connected. The L2 needs 12 V and must never see the pack
directly: a full 4S pack is 16.8 V.

## Measure at the lab before printing the mount

When and how in the session: runbook step 2 ([`LAB_DAY.md`](LAB_DAY.md)).

Print `hardware_mount/v2/1_hole_gauge_x1` first (list of dimensions: `hardware_mount/v2/PRINT_NOTES.txt`). Then measure the deck, its holes, the wheel positions and what is under it. On the
5 November photos the camera sits on an adjustable ball head: replace that joint with a rigid one before calibrating,
because any knock voids the calibration.
