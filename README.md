# ED5_TUPM-26-4342_CALLANGAN — AGR-01: Evapotranspiration Engineering Data Analytics

🌐 **Live Web Application:** [https://onrender.com](https://ed5-tupm-26-4342-callangan.onrender.com)  
*(Note: Hosted on Render's free tier—allow ~30–50 seconds for the server to wake up on the first visit.)*

## Overview
This Flask web application extends Laboratory Activity 10 into an Engineering Data Analytics platform for **Topic ID: AGR-01 (Evapotranspiration Rates)**. It models daily Reference Evapotranspiration ($ET_0$, mm/day) using the standardized **FAO-56 Penman-Monteith** equation across two contrasting Philippine agroclimatic zones (**Lowland Nueva Ecija** vs. **Highland Benguet**) using 2023–2025 NASA POWER Agroclimatology daily observations.

## Setup & Local Execution
1. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run the 8-stage analytics pipeline:
   ```bash
   python analytics.py
   ```
4. Launch the Flask web application:
   ```bash
   python app.py
   ```
5. Open `http://127.0.0.1:5000`, register an account, and sign in to view the protected Research Dashboard, Dataset summary, 3 static graphs, and 2 playable animations.
