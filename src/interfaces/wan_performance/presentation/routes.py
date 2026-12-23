"""Register the WAN Performance blueprint, which serves cached live pages only."""

from flask import Blueprint

from src.interfaces.wan_performance.presentation.live_routes import live_bp

wan_performance_bp = Blueprint(  # Own every WAN page under one URL prefix.
    "wan_performance",
    __name__,
    url_prefix="/wan-performance",
    template_folder="templates",
)
wan_performance_bp.register_blueprint(live_bp)  # Mount the cached live pages under /wan-performance/live.
