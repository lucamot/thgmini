# Legal scope of this project

This document states what is in the repository and what is deliberately not
here.  It is information, not legal advice.

## What this project contains

* **Original code** written for this project (GUI, capture, decode, tools,
  tests), released under the MIT license in `LICENSE`.
* **Measurements and facts** about how the camera behaves: USB topology,
  bulk-transfer framing, frame layout, the radiometric model structure, fitted
  calibration scalars, palette colors.  All of these were measured from the
  hardware itself and from the device's *own output* — rendered frames and
  saved JPEG snapshots — using only public interfaces.  Factual and functional
  information of this kind is not copyrightable subject matter.
* **The vendor palette LUT**, measured pixel-exact from the colour legend bar
  of the device's own rendered output.  The extraction method is published
  (`docs/TEMPERATURE.md` §7) so any owner of the hardware can reproduce it
  independently; the embedded copy is a convenience with unambiguous
  provenance.

## What is deliberately NOT in this repository

* **Any third-party proprietary code or binaries.**  Nothing from other
  vendors' software is included, linked, bundled or derived verbatim; the
  radiometric model was derived from published physics (Stefan-Boltzmann
  radiance balance), not from anyone else's implementation.
* **User captures, JPEGs, videos, `.npy` files.**  Thermal imagery is
  personal-data-adjacent (faces, rooms); `.gitignore` excludes all binary
  artifacts.  The repository ships code and documentation only.
* **Trademarks.**  All product and company names are used nominatively
  ("compatible with …").  This project is not affiliated with, endorsed by, or
  a product of any vendor; trademarks belong to their owners.
* **Personal identifiers.**  Device serials, account names and local paths are
  not committed; the UI reads the serial at runtime from the device and
  displays it locally only.

## The macOS plug-in race

The camera is claimed by a macOS system component after enumeration.  This
project obtains the stream through the **public libusb API** by racing for the
interface at plug-in time.  It does not patch, hook, disable or kill any
system component.  Documentation explicitly warns against killing system
processes to "free" the device (observed to freeze the machine).  No
circumvention of a technical protection measure on copyrighted work is
involved: the data path being used is the device's own public USB interface.

## Dependencies and licenses

| dependency | license | relation |
|---|---|---|
| Python / tkinter | PSF | runtime, system-provided |
| NumPy | BSD-3-Clause | runtime |
| Pillow | MIT-CMU style | runtime |
| pyusb | BSD-3-Clause | runtime |
| libusb | LGPL-2.1-or-later | **runtime only**, loaded by pyusb from the system package; never bundled, linked or modified → no copyleft obligation on this project's code |

If you redistribute thgmini, keep the `LICENSE` file and attribute these
dependencies in your package metadata.

## No warranty

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND (see
`LICENSE`).  Thermographic measurements from this device are indicative;
they are **not** medical, industrial-safety or legal-grade measurements.