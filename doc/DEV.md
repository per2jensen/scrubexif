

# Various DEV tips

## Preparing privacy-safe camera fixtures

Real camera JPEGs are the best way to exercise metadata, compression, and IFD
structures that synthetic images do not reproduce. Committing untouched camera
files is unsafe because they can contain GPS coordinates, serial numbers, owner
names, copyright text, and embedded thumbnails.

Use `scripts/prepare_camera_fixtures.py` to create a redacted corpus from local
camera photos:

```bash
python3 scripts/prepare_camera_fixtures.py \
  --input-dir /path/to/private/camera-photos \
  --output-dir tests/assets/camera \
  --manifest tests/assets/camera/manifest.json
```

The script copies every `.jpg` / `.jpeg` in the input directory and:

- removes real GPS, serial numbers, owner, artist, copyright, unique image IDs,
  host computer, lens model/info/make, publisher, creator tool, derived-from
  references, XMP rights/creator/history, IPTC, JPEG comments, maker notes, and
  embedded images;
- writes synthetic serial numbers with a `CAMERA-TEST-` prefix;
- writes `FixtureCamera` / `FixtureModel` as the camera make and model;
- writes neutral 90.0° N / 0.0° E GPS coordinates;
- writes controlled `FixtureRights`, `FixtureDescription`, `FixtureCity`, and
  `FixtureCaption` values into XMP and IPTC so removal tests have known data to
  prove they scrub;
- verifies the result with the independent JPEG auditor;
- records SHA-256 digests and the applied synthetic values in a manifest.

Keep the private originals out of the repository. `tests/private-assets/` is
already ignored by Git and remains the place for full-fidelity local testing.
Commit only the redacted `tests/assets/camera/` output and its manifest.

## Nautilus :dev copy

```bash
docker rm scrubexif-nautilus-dev-pin 2>/dev/null
docker rmi scrubexif:nautilus-dev    2> /dev/null

docker tag scrubexif:dev scrubexif:nautilus-dev
docker create \
  --name scrubexif-nautilus-dev-pin \
  scrubexif:nautilus-dev >/dev/null
```
