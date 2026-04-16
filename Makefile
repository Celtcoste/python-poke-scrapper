help:			##Shows help
	@cat makefile | grep "##." | sed '2d;s/##//;s/://'

DATABASE_DIR = database/
DATABASE_SOURCE = database/database.py

database:		##Use database
	@python3 $(DATABASE_SOURCE)

run:
	@python3 -m main

dry-run:
	@python3 -m main --dry-run 

interactive-run:
	@python3 -m main --interactive

scrape-series-icons:
	@python3 scrape_images.py series

scrape-series-icons-dry:
	@python3 scrape_images.py series --dry-run

scrape-card-images:
	@python3 scrape_images.py cards

scrape-card-images-dry:
	@python3 scrape_images.py cards --dry-run