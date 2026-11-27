# Truederm by Dr. Rajat

Website for **Truederm by Dr. Rajat**, a skin, hair and aesthetics clinic in Lajpat Nagar II, New Delhi.

## What's inside
- `index.html` – the complete website in one file (all pages, styles, scripts and images are built in)
- `.nojekyll` – tells GitHub Pages to serve the site as-is

## Publish with GitHub Pages
1. Upload these files to the root of a GitHub repository.
2. In the repository, open **Settings → Pages**.
3. Under **Build and deployment**, choose **Deploy from a branch**, select the `main` branch and the `/ (root)` folder, then save.
4. After a minute or two, the site is live at `https://<your-username>.github.io/<repository-name>/`.

## Editing contact details
Clinic phone, WhatsApp number, address, timings and the Google rating are in the `CONFIG` block near the top of the script in `index.html`.

To show live Google reviews, add a Google Maps Platform API key (Places API (New), restricted to your website's domain) to `apiKey` inside `CONFIG.google`.
