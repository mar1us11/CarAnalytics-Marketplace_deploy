from sqlalchemy import Select, func, select, or_
from sqlalchemy.orm import Session

from models import Listing


SORTABLE_COLUMNS = {
    "score": Listing.score,
    "price_eur": Listing.price_eur,
    "year": Listing.year,
    "mileage": Listing.mileage,
}


_OPTIONS_CACHE: dict = {}
_STATIC_FIELDS_CACHE: dict = {}


def clear_options_cache():
    _OPTIONS_CACHE.clear()
    _STATIC_FIELDS_CACHE.clear()


class ListingsRepository:
    """Builds parameterized SQLAlchemy queries for the scraped inventory."""

    def __init__(self, db: Session):
        self.db = db

    def filtered_statement(self, filters) -> Select:
        statement = select(Listing)
        
        if filters.brand:
            statement = statement.where(Listing.brand.in_(filters.brand))
            
            if filters.model:
                subq_brands = select(Listing.brand).where(Listing.model.in_(filters.model)).scalar_subquery()
                statement = statement.where(
                    or_(
                        Listing.model.in_(filters.model),
                        Listing.brand.not_in(subq_brands)
                    )
                )
                
                if filters.generation:
                    subq_models = select(Listing.model).where(Listing.generation.in_(filters.generation)).scalar_subquery()
                    statement = statement.where(
                        or_(
                            Listing.generation.in_(filters.generation),
                            Listing.model.not_in(subq_models)
                        )
                    )
        elif filters.model:
            statement = statement.where(Listing.model.in_(filters.model))
            if filters.generation:
                subq_models = select(Listing.model).where(Listing.generation.in_(filters.generation)).scalar_subquery()
                statement = statement.where(
                    or_(
                        Listing.generation.in_(filters.generation),
                        Listing.model.not_in(subq_models)
                    )
                )

        multi_value_columns = {
            "fuel_type": Listing.fuel_type,
            "gearbox": Listing.gearbox,
            "body_types": Listing.body_type,
            "state": Listing.state,
            "drivetrains": Listing.drivetrain,
            "seller_type": Listing.seller_type,
            "registration_country": Listing.registration_country,
            "classes": Listing.class_,
        }
        for name, column in multi_value_columns.items():
            values = getattr(filters, name)
            if values:
                statement = statement.where(column.in_(values))

        ranges = {
            "price": (Listing.price_eur, filters.price_min, filters.price_max),
            "mileage": (Listing.mileage, filters.mileage_min, filters.mileage_max),
            "year": (Listing.year, filters.year_min, filters.year_max),
            "engine": (Listing.engine, filters.engine_min, filters.engine_max),
            "horsepower": (Listing.horsepower, filters.horsepower_min, filters.horsepower_max),
            "doors": (Listing.doors, filters.doors_min, filters.doors_max),
            "seats": (Listing.seats, filters.seats_min, filters.seats_max),
            "score": (Listing.score, filters.score_min, filters.score_max),
        }
        for column, lower, upper in ranges.values():
            if lower is not None:
                statement = statement.where(column >= lower)
            if upper is not None:
                statement = statement.where(column <= upper)

        return self._apply_ordering(statement, filters.sort_by, filters.sort_order)

    @staticmethod
    def _apply_ordering(statement: Select, sort_by: str | None, sort_order: str | None) -> Select:
        if sort_by is None:
            return statement.order_by(Listing.id.asc())
        column = SORTABLE_COLUMNS[sort_by]
        direction = sort_order or "asc"
        ordered_column = column.desc().nullslast() if direction == "desc" else column.asc().nullslast()
        return statement.order_by(ordered_column, Listing.id.asc())

    def get_all(self, filters, limit=100, offset=0):
        statement = self.filtered_statement(filters).offset(offset).limit(limit)
        return self.db.scalars(statement).all()

    def get_page(self, filters, page: int, limit: int):
        statement = self.filtered_statement(filters)
        total = self.db.scalar(select(func.count()).select_from(statement.order_by(None).subquery())) or 0
        items = self.db.scalars(statement.offset((page - 1) * limit).limit(limit)).all()
        return items, total

    def get_by_id(self, listing_id: int):
        return self.db.get(Listing, listing_id)

    def get_vehicle_year_ranges(self, filters):
        statement = self.filtered_statement(filters).order_by(None).with_only_columns(
            Listing.brand, Listing.model, Listing.generation,
            func.min(Listing.year).label("year_min"),
            func.max(Listing.year).label("year_max"),
        ).group_by(Listing.brand, Listing.model, Listing.generation)
        return self.db.execute(statement).all()

    def get_options(self, brand=None, model=None, generation=None):
        """Return exact inventory values; only vehicle identity fields cascade."""
        cache_key = (brand, model, generation)
        if cache_key in _OPTIONS_CACHE:
            return _OPTIONS_CACHE[cache_key]

        def distinct(column, *conditions):
            statement = select(column).where(column.is_not(None), *conditions).distinct().order_by(column)
            return self.db.scalars(statement).all()

        identity = [Listing.brand == brand, Listing.model == model]
        if generation is not None:
            identity.append(Listing.generation == generation)

        if not _STATIC_FIELDS_CACHE:
            for field in ("fuel_type", "engine", "gearbox", "drivetrain", "body_type"):
                _STATIC_FIELDS_CACHE[field] = distinct(getattr(Listing, field))

        result = {
            "brand": distinct(Listing.brand),
            "model": distinct(Listing.model, Listing.brand == brand) if brand is not None else [],
            "generation": distinct(Listing.generation, Listing.brand == brand, Listing.model == model)
            if brand is not None and model is not None else [],
            **_STATIC_FIELDS_CACHE,
            "class": distinct(Listing.class_, *identity) if brand is not None and model is not None else [],
        }

        _OPTIONS_CACHE[cache_key] = result
        return result
