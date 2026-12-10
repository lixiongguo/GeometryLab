// Headless caustic renderer for the GeometryLab/CPUPathTracing project.
// Reuses debug_gui_core.hpp (scene JSON parsing, caustic photon grid, camera)
// but skips the GLFW/ImGui window so it can run from a script.
//
// usage: caustic_cli scene.json [width] [height] [view.ppm] [map.ppm]
#include "debug_gui_core.hpp"

#include <cstdlib>
#include <fstream>
#include <iostream>

int main(int argc, char **argv) {
    if (argc < 2) {
        std::cerr << "usage: caustic_cli scene.json [width] [height] [view.ppm] [map.ppm]\n";
        return 2;
    }
    const int width = argc > 2 ? std::atoi(argv[2]) : 640;
    const int height = argc > 3 ? std::atoi(argv[3]) : 480;
    const std::filesystem::path view_path = argc > 4 ? argv[4] : "caustic_view.ppm";
    const std::filesystem::path map_path = argc > 5 ? argv[5] : "caustic_map.ppm";

    try {
        const SceneDesc desc = loadSceneDesc(argv[1]);
        auto triangles = loadObjTriangles(desc.meshPath, static_cast<size_t>(std::max(0, desc.triMax)));
        if (triangles.empty()) {
            throw std::runtime_error("OBJ 没有读到三角形: " + desc.meshPath.string());
        }
        std::cout << "triangles=" << triangles.size() << " eta=" << desc.eta << "\n";

        AppState app(width, height, desc, std::move(triangles));
        app.renderBatch();
        std::cout << app.note << "\n";

        writePPM(app.film, view_path, true);

        const int bins = app.causticBins;
        std::ofstream map(map_path, std::ios::binary);
        if (!map) throw std::runtime_error("无法写入焦散图: " + map_path.string());
        map << "P6\n" << bins << " " << bins << "\n255\n";
        for (int y = 0; y < bins; ++y) {
            for (int x = 0; x < bins; ++x) {
                const float value = app.caustic[static_cast<size_t>(y * bins + x)];
                const float shade = std::pow(glm::clamp(value, 0.f, 1.f), 1.f / 2.2f);
                const uint8_t rgb[3] = {
                    static_cast<uint8_t>(shade * 255),
                    static_cast<uint8_t>(shade * 235),
                    static_cast<uint8_t>(shade * 120),
                };
                map.write(reinterpret_cast<const char *>(rgb), 3);
            }
        }
        std::cout << "view=" << view_path.string() << "\n";
        std::cout << "map=" << map_path.string() << "\n";
    } catch (const std::exception &error) {
        std::cerr << "error: " << error.what() << "\n";
        return 1;
    }
    return 0;
}
