def apply_weather(client, weather, expected_world_id=None):
    world = client.get_world()
    if expected_world_id is not None and int(world.id) != expected_world_id:
        raise RuntimeError("The CARLA world changed. Synchronize the world first.")
    world.set_weather(weather)
    return world
