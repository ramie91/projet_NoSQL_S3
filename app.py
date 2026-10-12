from mapgarage import create_app, socketio, start_reconciler

app = create_app()

if __name__ == "__main__":
    start_reconciler(app)
    socketio.run(app, host="0.0.0.0", port=8000, debug=False)
