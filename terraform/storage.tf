# ------------------------------------------------------------------------------
# STORAGE POOL CONFIGURATION
# ------------------------------------------------------------------------------
resource "libvirt_pool" "k3s_pool" {
  name = "k3s-pool"
  type = "dir"

  target = {
    path = "/var/lib/libvirt/k3s-pool"
    permissions = {
      mode = "0755"
    }
  }
}

# ------------------------------------------------------------------------------
# LOCAL IMAGE CACHE
# ------------------------------------------------------------------------------
# Kept outside the storage pool so it survives `terraform destroy`.
# Delete the cached file to fetch a newer image on the next rebuild.
locals {
  debian_image_url   = "https://cloud.debian.org/images/cloud/bookworm/latest/debian-12-generic-amd64.qcow2"
  debian_image_cache = pathexpand("~/.cache/k3s-at-home/debian-12-generic-amd64.qcow2")
}

resource "terraform_data" "debian_image" {
  provisioner "local-exec" {
    environment = {
      IMAGE_URL  = local.debian_image_url
      IMAGE_FILE = local.debian_image_cache
    }

    # Download to a .part file first, so an interrupted download is never used.
    command = <<-EOT
      set -e
      if [ -f "$IMAGE_FILE" ]; then
        echo "Using cached image: $IMAGE_FILE"
        exit 0
      fi
      mkdir -p "$(dirname "$IMAGE_FILE")"
      curl --fail --location --silent --show-error --retry 3 --output "$IMAGE_FILE.part" "$IMAGE_URL"
      mv "$IMAGE_FILE.part" "$IMAGE_FILE"
    EOT
  }
}

# ------------------------------------------------------------------------------
# VOLUMES (BASE IMAGE & NODE DISKS)
# ------------------------------------------------------------------------------
resource "libvirt_volume" "k3s_base_volume" {
  name = "debian-12-base.qcow2"
  pool = libvirt_pool.k3s_pool.name

  target = {
    format = {
      type = "qcow2"
    }
  }

  create = {
    content = {
      url = local.debian_image_cache
    }
  }

  depends_on = [terraform_data.debian_image]

  # The source only matters at creation, so leave an existing volume alone.
  lifecycle {
    ignore_changes = [create]
  }
}

resource "libvirt_volume" "k3s_node_volume" {
  for_each = local.k3s
  name     = "${each.key}-disk.qcow2"
  pool     = libvirt_pool.k3s_pool.name
  capacity = each.value.incGB * 1073741824

  target = {
    format = { type = "qcow2" }
  }

  backing_store = {
    path   = libvirt_volume.k3s_base_volume.path
    format = { type = "qcow2" }
  }
}
