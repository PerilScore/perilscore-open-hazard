#!/usr/bin/env python3
"""
Simple Flask server to serve H3 cell data from parquet files using DuckDB.
"""

from flask import Flask, jsonify, send_from_directory
from flask_cors import CORS
import duckdb
import os

app = Flask(__name__, static_folder='.')
CORS(app)

# Initialize DuckDB connection
conn = duckdb.connect(':memory:')

# Base directory (parent of shared/)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Default to hurricane scores - can be extended for multi-peril
PERIL = os.environ.get('PERIL', 'hurricane')
DATA_DIR = os.path.join(BASE_DIR, PERIL, 'output')


def parquet_candidates(level):
    """Return score parquet candidates in preferred order."""
    return [
        os.path.join(DATA_DIR, f'h3_{PERIL}_scores_v2_level{level}.parquet'),
        os.path.join(DATA_DIR, f'h3_{PERIL}_scores_level{level}.parquet'),
        os.path.join(DATA_DIR, f'h3_cells_level{level}.parquet'),
    ]


def resolve_parquet_file(level):
    for candidate in parquet_candidates(level):
        if os.path.exists(candidate):
            return candidate
    return None


def available_columns(parquet_file):
    column_check = f"DESCRIBE SELECT * FROM read_parquet('{parquet_file}')"
    columns_result = conn.execute(column_check).fetchall()
    return [row[0] for row in columns_result]


def select_columns(columns, detail=False):
    """Build a stable API projection from whatever a peril output provides."""
    score_col = 'score' if 'score' in columns else f'{PERIL}_score' if f'{PERIL}_score' in columns else None
    base_cols = ['h3_cell', 'state', 'county']
    selected = [col for col in base_cols if col in columns]
    if score_col:
        selected.append(score_col)

    optional_cols = [
        'band', 'confidence',
        'hail_score', 'hail_score_v2', 'hail_model_confidence_score',
        'p_1in_annual', 'p_2in_annual', 'p_2_75in_annual',
        'hail_1in50_in', 'hail_1in100_in',
        'hail_physics_potential_score', 'hail_impact_energy_score',
        'data_quality', 'data_sources', 'underwriting_note',
        'score_track_density', 'score_distance_coast', 'score_max_intensity', 'score_track_frequency',
    ]
    if detail:
        optional_cols.extend([
            'hail_source_coverage_level', 'hail_source_coverage_note',
            'hail_data_completeness_score', 'hail_data_quality_score',
            'hail_credibility_weight', 'hail_score_std_err_proxy',
            'model_version', 'last_updated',
        ])

    selected.extend([col for col in optional_cols if col in columns and col not in selected])
    return selected, score_col


def row_to_dict(row, selected, score_col, level=None):
    values = dict(zip(selected, row))
    cell_data = {
        'h3_cell': values.get('h3_cell', ''),
        'state': values.get('state') or '',
        'county': values.get('county') or '',
        'score': values.get(score_col) if score_col else None,
    }
    if level is not None:
        cell_data['level'] = level

    for key, value in values.items():
        if key in {'h3_cell', 'state', 'county'} or key == score_col:
            continue
        cell_data[key] = value
    return cell_data

@app.route('/')
def index():
    """Serve the main HTML page."""
    return send_from_directory('.', 'index.html')

@app.route('/<path:filename>')
def serve_static(filename):
    """Serve static files like images."""
    # Only serve specific file types for security
    allowed_extensions = {'.png', '.jpg', '.jpeg', '.gif', '.svg', '.ico', '.css', '.js'}
    ext = os.path.splitext(filename)[1].lower()

    if ext in allowed_extensions and os.path.exists(filename):
        return send_from_directory('.', filename)

    # Return 404 for other files or if trying to access API routes
    return jsonify({'error': 'Not found'}), 404

@app.route('/api/cells/<int:level>')
def get_cells(level):
    """Get all H3 cells for the specified resolution level."""
    if level not in [4, 5, 7, 8]:
        return jsonify({'error': 'Invalid level. Must be 4, 5, 7, or 8.'}), 400

    parquet_file = resolve_parquet_file(level)

    if not parquet_file:
        return jsonify({'error': f'No score parquet found for {PERIL} level {level}.'}), 404

    try:
        columns = available_columns(parquet_file)
        selected, score_col = select_columns(columns, detail=False)
        query = f"""
            SELECT {', '.join(selected)}
            FROM read_parquet('{parquet_file}')
        """

        result = conn.execute(query).fetchall()

        # Convert to list of dictionaries
        cells = []
        for row in result:
            cells.append(row_to_dict(row, selected, score_col))

        return jsonify({
            'level': level,
            'count': len(cells),
            'cells': cells
        })

    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/cell/<cell_id>')
def get_cell(cell_id):
    """Get details for a specific H3 cell."""
    try:
        # Search in all parquet files
        for level in [4, 5, 7, 8]:
            parquet_file = resolve_parquet_file(level)
            if parquet_file:
                columns = available_columns(parquet_file)
                selected, score_col = select_columns(columns, detail=True)
                query = f"""
                    SELECT {', '.join(selected)}
                    FROM read_parquet('{parquet_file}')
                    WHERE h3_cell = ?
                """

                result = conn.execute(query, [cell_id]).fetchone()

                if result:
                    return jsonify(row_to_dict(result, selected, score_col, level=level))

        return jsonify({'error': 'Cell not found'}), 404

    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    print("=" * 60)
    print("H3 Score Preview Server")
    print("=" * 60)
    print(f"\nPeril: {PERIL}")
    print(f"Data directory: {DATA_DIR}")
    print("\nStarting server at http://localhost:5000")
    print("Set PERIL env var to switch perils (e.g., PERIL=wildfire)")
    print("Press Ctrl+C to stop the server\n")
    print("=" * 60)
    app.run(debug=True, host='0.0.0.0', port=5000)
