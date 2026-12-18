# Source: Medical Appointment No Shows (Kaggle)

| | |
|---|---|
| Dataset | Medical Appointment No Shows |
| Creator | Joni Hoppen (Kaggle username: `joniarroba`) |
| Requested credit | Joni Hoppen and Aquarela Analytics |
| Original source | https://www.kaggle.com/datasets/joniarroba/noshowappointments |
| Licence | CC BY-NC-SA 4.0: https://creativecommons.org/licenses/by-nc-sa/4.0/ |
| File | `KaggleV2-May-2016.csv` (110,527 appointments, 14 columns, Brazil, 2016) |
| SHA-256 | `9132d3e7d0246617df9041d3764f20ad6f08e7b0d9f0997fa254fc5e52eda27d` |

## Licence conditions (summary)

- **Attribution:** credit the creator, link to the licence and say whether changes were made.
- **Non-commercial:** the data may not be used for commercial purposes.
- **ShareAlike:** any shared adaptation must use the same licence.

This summary is not a substitute for the licence text at the link above.

## How this project uses it

- `KaggleV2-May-2016.csv` is the **unchanged original** file.
- Notebook `01_data_generation.ipynb` writes a separate prepared copy to `data/processed/real/real_no_show_prepared.csv`. That copy is generated locally and not stored in this repository.
- The dataset has been prepared but **not yet analysed**, and it is never combined with the synthetic hospital data.

To check the file is unchanged, run this from the repository root:

```bash
shasum -a 256 data/raw/real/KaggleV2-May-2016.csv
```

The output should match the SHA-256 value above.
