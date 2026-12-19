# Club Assets

This folder contains brand image assets used by the Hoops Planner application.
The checked-in files are **generic Hoops Planner placeholders** (no real-world
club identity) — replace them with your own club's branding when deploying.

## Files

| File | Description | Recommended Size |
|------|-------------|-----------------|
| `club-logo.png` | Club logo / emblem (icon-style) | ~200×200px |
| `club-logo-full.png` | Full club logo with text | ~800×400px |
| `club-photo.jpg` | Club or team photo for branding | ~1920×1080px |
| `signature.jpg` | Signature image (e.g., coach signature) | ~400×100px |

## Usage

`club-logo.png` is referenced by the PDF export (`pdf_export.py`) and must keep
that filename. The others are available for future use in email notifications,
PDF exports, and the web interface.

To use your own assets:
1. Replace the placeholder files with your own images
2. Keep the same filenames
3. Restart the application if needed

## Notes

- These files ARE tracked in version control: the Docker build copies `media/assets/` into the image (see `Dockerfile`), so they must stay present
- Use PNG for logos with transparency, JPG for photos
- Keep file sizes reasonable (< 2MB each)
